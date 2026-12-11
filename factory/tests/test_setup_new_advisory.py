"""Issue #440: set-up's first push and a security advisory published after the starter release.

Only set-up's first push may go on past a failing package audit, and only when the audit is the
one failed step and every advisory it reports was published after the release. git runs for
real and a bare repository stands in for `origin`; `make check`, osv-scanner and `gh` are
answered by stand-ins."""
import datetime
import json
from pathlib import Path

import pytest
from setup import first_push as fp
from setup import fresh_history as fh
from setup import new_advisory as na
from setup import new_project_path as npp
from setup.stages import run_stages

from setup_fakes import FakeRun, ScriptedAsk, git, write
from test_setup_first_push import (
    REPO,
    RUN_URL,
    bare,
    commands,
    context,
    full_starter,
    head,
    run_json,
    stages,
)
from test_setup_new_project import FULL, fake_run


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    """A name and an email for every commit these tests make, as on a person's machine. CI's
    clean container has none in its git config, so without it git refuses the commits."""
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "Dev")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "dev@example.org")

RELEASE = "1.0.13"
RELEASE_DAY = "2026-11-19"
CHANGELOG = f"""# Factory changelog

## Unreleased

## {RELEASE} - {RELEASE_DAY}

- A line.

## 1.0.12 - 2026-11-18

- Another line.
"""
AUDIT = ('osv-scanner scan source --config "$FACTORY_GATE/factory/osv-scanner.toml" '
         "--lockfile frontend/pnpm-lock.yaml")
ISSUE_URL = f"https://github.com/{REPO}/issues/7"
GATE_ONLY_AUDIT = ("start    lint\npass     secret_scan (3 ms)\n"
                   "not run  routing (optional: no model scorecard yet) (17 ms)\n"
                   "pass     lint (5 ms)\nfail     dep_audit (9 ms)\n"
                   "pass     typecheck (4 ms)\npass     test (12 ms)\n"
                   "== dep_audit failed ==\n$ osv-scanner ...\n(exit 1)")
GATE_TWO = GATE_ONLY_AUDIT.replace("pass     test (12 ms)", "fail     test (12 ms)")
NEW = "2026-12-01T18:06:47Z"        # after the release day
OLD = "2026-11-02T10:00:00Z"        # before it
SAME_DAY = f"{RELEASE_DAY}T23:59:00Z"
FIRST_THREE = ("Check the step list", "First commit", "First push")


def osv_json(*found: tuple[str, str, str, str | None]) -> str:
    """osv-scanner's JSON: (advisory, package, version, published) each."""
    packages = []
    for ident, name, version, published in found:
        advisory = {"id": ident, "aliases": [f"CVE-{ident[-4:]}"]}
        if published is not None:
            advisory["published"] = published
        packages.append({"package": {"name": name, "version": version, "ecosystem": "npm"},
                         "vulnerabilities": [advisory], "groups": [{"ids": [ident]}]})
    return json.dumps({"results": [{"source": {"path": "frontend/pnpm-lock.yaml",
                                               "type": "lockfile"}, "packages": packages}]})


ONE_NEW = osv_json(("GHSA-c859-jr93-m5j4", "minimatch", "10.2.6", NEW))
TWO_NEW = osv_json(("GHSA-c859-jr93-m5j4", "minimatch", "10.2.6", NEW),
                   ("GHSA-ghv9-86vm-4v8m", "cross-spawn", "7.0.6", "2026-12-01T09:00:00Z"))


def release_files(root: Path, changelog: str = CHANGELOG, version: str = RELEASE,
                  audit: str = AUDIT) -> None:
    """The starter's release files and its package audit, committed as the starter's own."""
    write(root / "factory/VERSION", f"{version}\n")
    write(root / "factory/CHANGELOG.md", changelog)
    config = root / ".factory/config.env"
    config.write_text(config.read_text(encoding="utf-8") + f"DEP_AUDIT_CMD={audit}\n",
                      encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "The starter's release files")
    git(root, "fetch", "-q", "origin")


@pytest.fixture(autouse=True)
def starter_record(monkeypatch):
    """The installer's record in a fresh history's first commit: the small starter has no
    factory layer, so only its `starter_commit` is written, as the installer would (HEAD is
    still the starter's commit when set-up asks for the record)."""
    def record(root: Path) -> str:
        return json.dumps({"starter_commit": git(root, "rev-parse", "HEAD").strip()}) + "\n"
    monkeypatch.setattr(fh, "record_text", record)


CHANGELOG_12 = CHANGELOG.replace(f"## {RELEASE} - {RELEASE_DAY}\n\n- A line.\n\n", "")


def starter_at_release(tmp_path: Path, history: str = "fresh", older: bool = False, **files):
    """after_github's project, from a starter that holds the release files. A fresh history
    by default, set-up's own: the only one on which the exception applies (fix round 2).
    `older`: the starter made release 1.0.12 (`starter/main~1`) before this one."""
    root = full_starter(tmp_path)
    if older:
        write(root / "factory/VERSION", "1.0.12\n")
        write(root / "factory/CHANGELOG.md", CHANGELOG_12)
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "Release 1.0.12")
    release_files(root, **files)
    ask = ScriptedAsk(list(FULL))
    assert run_stages(context(root, ask, fake_run(), history=history),
                      npp.new_project_stages("demo")) == 0
    ask.finished()
    origin = bare(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", str(origin))
    return root, origin, {"name": "demo", "issue": "1", "repo": REPO, "history": history,
                          "owner_type": "Organization", "token_expires": "2027-02-02"}


def answers(gate: str = GATE_ONLY_AUDIT, scan: tuple[int, str] = (1, ONE_NEW),
            more: dict | None = None) -> dict:
    return {("make", "check"): (2, gate), ("sh", "-c"): scan,
            ("gh", "issue", "list"): (0, "[]"),
            ("gh", "issue", "create"): (0, f"{ISSUE_URL}\n"), **(more or {})}


def pushes(run: FakeRun) -> list[list[str]]:
    return [call["command"] for call in run.calls if call["command"][:2] == ["git", "push"]]


def created(run: FakeRun) -> list[list[str]]:
    return [call["command"] for call in run.calls
            if call["command"][:3] == ["gh", "issue", "create"]]


def option(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


# --- the advisory is newer than the release: warn, open the issue, push with the hook

def test_a_new_advisory_warns_opens_an_issue_and_pushes_with_the_hook(tmp_path):
    root, origin, values = starter_at_release(tmp_path)
    run = FakeRun(answers(scan=(1, TWO_NEW)))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 0, lines
    # The push: that commit, by its ID, through the normal pre-push hook (no --no-verify).
    assert pushes(run) == [["git", "push", "origin", f"{head(root)}:refs/heads/main"]]
    push = next(call for call in run.calls if call["command"][:2] == ["git", "push"])
    assert push["show"] == fp.GATE_LINES and push["env"]["CHECK_BASE"] == ""
    assert git(origin, "rev-parse", "main").strip() == head(root)
    assert git(root, "rev-parse", "--abbrev-ref", "main@{upstream}").strip() == "origin/main"
    # The warning: short, and it names each advisory and package.
    text = "\n".join(lines)
    assert "Warning:" in text and RELEASE in text and RELEASE_DAY in text
    for words in ("GHSA-c859-jr93-m5j4", "minimatch 10.2.6", "GHSA-ghv9-86vm-4v8m",
                  "cross-spawn 7.0.6", "Issue #7 says what to do"):
        assert words in text, words
    assert fp.PUSH_AFTER not in lines
    # The issue, in the new project, before the push.
    [issue] = created(run)
    assert option(issue, "--repo") == REPO
    title, body = option(issue, "--title"), option(issue, "--body")
    for words in ("GHSA-c859-jr93-m5j4", "minimatch", "GHSA-ghv9-86vm-4v8m", "cross-spawn"):
        assert words in title and words in body, words
    for words in ("10.2.6", "7.0.6", "2026-12-01", "Update the package", "factory/osv-scanner.toml",
                  "reason", RELEASE, "https://osv.dev/vulnerability/GHSA-c859-jr93-m5j4"):
        assert words in body, words
    said = commands(run)
    assert said.index("make check") < said.index(" ".join(issue)) < \
        said.index(" ".join(pushes(run)[0]))
    # The scan: the project's own DEP_AUDIT_CMD, as JSON, from the top of the project.
    scan = next(call for call in run.calls if call["command"][:2] == ["sh", "-c"])
    assert scan["command"][2].startswith(AUDIT) and "--format json" in scan["command"][2]
    assert scan["cwd"] == root and scan["env"]["FACTORY_GATE"] == str(root)


def test_an_open_issue_with_the_same_title_is_not_opened_twice(tmp_path):
    root, _, values = starter_at_release(tmp_path)
    title = na.issue_title(na.read_scan(ONE_NEW))
    run = FakeRun(answers(more={("gh", "issue", "list"): (0, json.dumps(
        [{"number": 5, "title": title}]))}))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 0, lines
    assert created(run) == [] and "Issue #5 says what to do" in "\n".join(lines)
    assert len(pushes(run)) == 1


# --- anything else stops set-up as today: nothing is pushed and no issue is opened

GATE_STOP = "Stopped: the gate did not pass, so nothing was pushed"
AUDIT_STOP = "Stopped: the gate failed only on the package audit, and nothing was pushed: "
MOVED = "changed while it ran, so nothing was pushed"


def _stops(tmp_path, run: FakeRun, words: str = GATE_STOP, **files
           ) -> tuple[list[str], Path, Path]:
    root, origin, values = starter_at_release(tmp_path, **files)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 2, lines
    assert pushes(run) == [] and created(run) == []
    assert git(origin, "branch", "--list").strip() == ""
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert words in stop, stop
    return lines, root, origin


@pytest.mark.parametrize("scan", [
    (1, osv_json(("GHSA-old0-0000-0000", "braces", "3.0.3", OLD))),
    (1, osv_json(("GHSA-same-0000-0000", "braces", "3.0.3", SAME_DAY))),
    # one new and one old: the old one stops it
    (1, osv_json(("GHSA-c859-jr93-m5j4", "minimatch", "10.2.6", NEW),
                 ("GHSA-old0-0000-0000", "braces", "3.0.3", OLD))),
    (1, osv_json(("GHSA-c859-jr93-m5j4", "minimatch", "10.2.6", None))),     # no date
    (1, osv_json(("GHSA-c859-jr93-m5j4", "minimatch", "10.2.6", "soon"))),   # not a date
    (1, "not json"),
    (1, json.dumps({"results": []})),       # the audit failed, but no advisory explains it
    (0, ONE_NEW),                           # the scanner says nothing was found
    (128, ONE_NEW),                         # the scanner failed
], ids=["older", "same-day", "one-older", "no-date", "bad-date", "not-json", "none", "exit-0",
        "scanner-error"])
def test_an_advisory_not_newer_than_the_release_or_an_unreadable_scan_stops(tmp_path, scan):
    lines, _, _ = _stops(tmp_path, FakeRun(answers(scan=scan)), AUDIT_STOP)
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert ("not after the starter release" in stop and "Fix or accept it first" in stop) or \
        na.SCAN_UNREADABLE in stop


def test_another_failing_step_stops_and_does_not_scan(tmp_path):
    run = FakeRun(answers(gate=GATE_TWO))
    _stops(tmp_path, run)
    assert not any(call["command"][:2] == ["sh", "-c"] for call in run.calls)


@pytest.mark.parametrize("gate", ["fail     test (12 ms)", "", "make: *** [check] Error 2"])
def test_a_gate_that_did_not_fail_on_the_audit_stops(tmp_path, gate):
    _stops(tmp_path, FakeRun(answers(gate=gate)))


@pytest.mark.parametrize("files", [
    {"changelog": CHANGELOG.replace(f"## {RELEASE} - {RELEASE_DAY}", f"## {RELEASE}")},
    {"changelog": CHANGELOG.replace(RELEASE_DAY, "2026-13-45")},
    {"version": "1.0.99"},
])
def test_an_unreadable_release_date_stops(tmp_path, files):
    _stops(tmp_path, FakeRun(answers()), AUDIT_STOP + na.NO_DATE, **files)


def test_an_audit_command_that_is_not_osv_scanner_stops(tmp_path):
    run = FakeRun(answers())
    _stops(tmp_path, run, na.SCAN_UNREADABLE, audit="other-tool scan source")
    assert not any(call["command"][:2] == ["sh", "-c"] for call in run.calls)


def test_an_issue_that_cannot_be_opened_stops_before_the_push(tmp_path):
    run = FakeRun(answers(more={("gh", "issue", "create"): (1, "HTTP 403: no")}))
    root, origin, values = starter_at_release(tmp_path)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 2
    assert pushes(run) == []
    assert any(line.startswith("Stopped: the issue about the advisories could not be opened")
               for line in lines), lines


class ChangesWhileTheGateRuns(FakeRun):
    def __call__(self, command, cwd, **kwargs):
        if command == ["make", "check"]:
            (cwd / "README.md").write_text("changed\n")
        return super().__call__(command, cwd, **kwargs)


def test_a_tree_that_changed_while_the_gate_ran_stops(tmp_path):
    run = ChangesWhileTheGateRuns(answers())
    _stops(tmp_path, run, MOVED)


def test_a_failed_hook_stops(tmp_path):
    run = FakeRun(answers(more={("git", "push"): (1, "fail     lint (3 ms)")}))
    root, origin, values = starter_at_release(tmp_path)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 2
    assert any(line.startswith("Stopped: the push did not go through") for line in lines)


def test_no_setting_or_variable_turns_the_exception_on(monkeypatch):
    """The exception reads no environment variable and no setting of its own: it is not in the
    code of the gate or of the hook, only in set-up's first push."""
    source = (Path(na.__file__)).read_text(encoding="utf-8")
    assert "os.environ" not in source and "getenv" not in source
    check = (Path(fp.__file__).parents[1] / "scripts/check.py").read_text(encoding="utf-8")
    assert "new_advisory" not in check


# --- the first CI run fails on the same advisories: set-up says so and goes on

CI_PREFIX = "factory-check\tRun the gate on the change\t2026-12-02T10:00:00.1Z "
CI_LOG_AUDIT = "".join(f"{CI_PREFIX}{line}\n" for line in GATE_ONLY_AUDIT.splitlines())
CI_LOG_OLD = ("factory-check\tRun the gate on the change\t2026-12-02T10:00:00.1Z "
                "pass     lint (5 ms)\n"
                "factory-check\tRun the gate on the change\t2026-12-02T10:00:00.2Z "
                "fail     dep_audit (9 ms)\n"
                "factory-check\tRun the gate on the change\t2026-12-02T10:00:00.3Z "
                "== dep_audit failed ==\n")
CI_LOG_TWO = CI_LOG_AUDIT + ("factory-check\tRun the gate on the change\t2026-12-02T10:00:00.4Z"
                             " fail     test (12 ms)\n")


def jobs_json(*jobs: tuple[str, str, list[tuple[str, str | None]]]) -> str:
    return json.dumps({"jobs": [{"name": name, "conclusion": conclusion,
                                 "steps": [{"name": step, "conclusion": result}
                                           for step, result in steps]}
                                for name, conclusion, steps in jobs]})


GATE_JOB = ("factory-check", "failure", [("Set up job", "success"), ("The gate", "success"),
                                         (fp.GATE_STEP, "failure"), ("The complete stage",
                                                                     "skipped"),
                                         ("Keep the gate's events", "success")])
ONLY_GATE = jobs_json(GATE_JOB)


class BeforeCi(FakeRun):
    """Runs `change` once, just before the first `gh run list` (after the push)."""

    def __init__(self, answers_, change):
        super().__init__(answers_)
        self.change = change

    def __call__(self, command, cwd, **kwargs):
        if command[:3] == ["gh", "run", "list"] and self.change is not None:
            self.change(cwd)
            self.change = None
        return super().__call__(command, cwd, **kwargs)


def _ci(tmp_path, log: str, scan=(1, ONE_NEW), jobs: str = ONLY_GATE, before_ci=None,
        issue_create=None) -> tuple[int, list[str], FakeRun]:
    root, _, values = starter_at_release(tmp_path)
    first = BeforeCi(answers(more={("gh", "run", "list"): (0, run_json("completed", "failure")),
                                  ("gh", "run", "watch"): (1, ""),
                                  ("gh", "run", "view", "11", "--repo", REPO, "--json"):
                                      (0, jobs),
                                  ("gh", "run", "view", "11", "--repo", REPO, "--log-failed"):
                                      (0, log)}), before_ci)
    if issue_create is not None:
        first.answers[("gh", "issue", "create")] = issue_create
    # The scan at the push finds the new advisory; the one after the CI run finds `scan`.
    first.answers[("sh", "-c")] = [(1, ONE_NEW), scan]
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), first, lines, **values)
    return run_stages(ctx, fp.first_push_stages()), lines, first


def test_a_first_ci_run_that_fails_only_on_the_new_advisories_goes_on(tmp_path):
    code, lines, run = _ci(tmp_path, CI_LOG_AUDIT)
    assert code == 0, lines
    views = [call["command"] for call in run.calls if call["command"][:3] ==
             ["gh", "run", "view"]]
    assert views == [["gh", "run", "view", "11", "--repo", REPO, "--json", "jobs"],
                     ["gh", "run", "view", "11", "--repo", REPO, "--log-failed"]]
    text = "\n".join(lines)
    assert "only on the package audit" in text and RUN_URL in text
    # M2: the summary never says the run passed, and the issue comes first under Waiting.
    summary = lines[lines.index("Summary") + 1:]
    said = "\n".join(summary)
    assert "All set." not in said and "passed" not in said, said
    assert summary[0].startswith("Set up, but CI is red") and "issue #7" in summary[0]
    assert "  Its first CI run failed, only on the package audit: see issue #7." in summary
    waiting = summary[summary.index("Waiting for you:") + 1]
    assert waiting.startswith("  First: issue #7.") and "factory/osv-scanner.toml" in waiting
    assert all(len(line) <= 120 for line in summary)


@pytest.mark.parametrize(("log", "scan"), [
    (CI_LOG_TWO, (1, ONE_NEW)),
    ("", (1, ONE_NEW)),
    (CI_LOG_AUDIT, (1, osv_json(("GHSA-old0-0000-0000", "braces", "3.0.3", OLD)))),
    (CI_LOG_AUDIT, (0, json.dumps({"results": []}))),
    (CI_LOG_OLD, (1, ONE_NEW)),
], ids=["another-step", "no-log", "older", "fixed-here", "steps-missing"])
def test_a_first_ci_run_that_failed_otherwise_stops(tmp_path, log, scan):
    code, lines, _ = _ci(tmp_path, log, scan)
    assert code == 2
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert "the first CI run did not pass" in stop


# --- the readers

@pytest.mark.parametrize("jobs", [
    jobs_json(GATE_JOB, ("other", "failure", [("x", "failure")])),
    jobs_json(("factory-check", "failure", [(fp.GATE_STEP, "failure"),
                                            ("The complete stage", "failure")])),
    jobs_json(("factory-check", "failure", [("Install the base tools", "failure")])),
    jobs_json(("factory-check", "cancelled", [(fp.GATE_STEP, "cancelled")])),
    jobs_json(),
    "not json",
], ids=["two-jobs", "two-steps", "other-step", "cancelled", "no-jobs", "not-json"])
def test_a_first_ci_run_whose_job_data_shows_another_failure_stops(tmp_path, jobs):
    code, lines, _ = _ci(tmp_path, CI_LOG_AUDIT, jobs=jobs)
    assert code == 2, lines


def test_the_gate_step_name_is_the_workflows():
    workflow = Path(fp.__file__).parents[2] / ".github/workflows/factory-check.yml"
    assert f"- name: {fp.GATE_STEP}\n" in workflow.read_text(encoding="utf-8")


def test_a_passed_first_ci_run_still_says_all_set(tmp_path):
    root, _, values = starter_at_release(tmp_path)
    run = FakeRun(answers(more={("gh", "run", "list"): (0, run_json()),
                                ("gh", "run", "watch"): (0, "")}))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, fp.first_push_stages()) == 0, lines
    summary = lines[lines.index("Summary") + 1:]
    assert summary[0] == "All set." and fp.CI_ADVISORIES not in ctx.values


@pytest.mark.parametrize(("text", "failed"), [
    (GATE_ONLY_AUDIT, {"dep_audit"}),
    (GATE_TWO, {"dep_audit", "test"}),
    ("not run  test (fast stage: no gate part the change touches has tests) (0 ms)", set()),
    ("fail     test:backend (why (nested)) (3 ms)", {"test:backend"}),
    (CI_LOG_AUDIT, {"dep_audit"}),
    ("FAIL tests/a.test.ts", set()),
])
def test_failed_steps_reads_the_gates_result_lines(text, failed):
    assert na.failed_steps(text) == failed


def test_the_release_is_read_from_the_recorded_starter_commit(tmp_path):
    root, _, values = starter_at_release(tmp_path)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0
    made = na.release(ctx)
    assert made.version == RELEASE and str(made.day) == RELEASE_DAY
    # A change not committed does not count: the committed tree is what set-up pushes.
    (root / "factory/CHANGELOG.md").write_text(CHANGELOG.replace(RELEASE_DAY, "2026-12-30"))
    assert str(na.release(ctx).day) == RELEASE_DAY


# --- #440 fix round 2: only a fresh history; a kept history stops as before #440

def _own_commit(root: Path, path: str, text: str) -> None:
    write(root / path, text)
    git(root, "add", path)
    git(root, "commit", "-q", "-m", "An own commit before set-up")


def _kept_stops(root, origin, values, scan=(1, ONE_NEW)) -> list[str]:
    run = FakeRun(answers(scan=scan))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 2, lines
    assert pushes(run) == [] and created(run) == []
    assert git(origin, "branch", "--list").strip() == ""
    assert f"{AUDIT_STOP}{na.KEPT}" in "\n".join(lines), lines
    # It stopped before the scan ran.
    assert not any(call["command"][:2] == ["sh", "-c"] for call in run.calls)
    return lines


def test_a_kept_history_stops_and_says_to_fix_or_accept_first(tmp_path):
    root, origin, values = starter_at_release(tmp_path, history="kept")
    lines = _kept_stops(root, origin, values)
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert "Fix or accept the advisory first" in stop and "factory/osv-scanner.toml" in stop


@pytest.mark.parametrize(("path", "text"), [
    ("factory/CHANGELOG.md", CHANGELOG.replace(RELEASE_DAY, "2026-10-01")),
    ("factory/VERSION", "1.0.12\n"),
])
def test_a_kept_history_with_an_own_commit_to_the_release_files_stops(tmp_path, path, text):
    root, origin, values = starter_at_release(tmp_path, history="kept")
    _own_commit(root, path, text)
    _kept_stops(root, origin, values, (1, osv_json(("GHSA-old0-0000-0000", "braces", "3.0.3",
                                                    OLD))))


def test_the_rereview_probe_older_tag_files_on_a_kept_history_stop(tmp_path):
    """Probe P1: the starter has v1.0.12 and v1.0.13; an own commit puts both release files back
    to v1.0.12's, and the advisory is from the 1.0.13 day. Before fix round 2 it was pushed."""
    root, origin, values = starter_at_release(tmp_path, history="kept")
    starter_commit = git(root, "rev-parse", "starter/main").strip()
    older = CHANGELOG.replace(f"## {RELEASE} - {RELEASE_DAY}\n\n- A line.\n\n", "")
    git(root, "checkout", "-q", "-b", "old", starter_commit)
    write(root / "factory/VERSION", "1.0.12\n")
    write(root / "factory/CHANGELOG.md", older)
    git(root, "commit", "-q", "-am", "Release 1.0.12")
    git(root, "tag", "v1.0.12")
    git(root, "tag", f"v{RELEASE}", starter_commit)
    git(root, "checkout", "-q", "main")
    git(root, "checkout", "v1.0.12", "--", "factory/VERSION", "factory/CHANGELOG.md")
    git(root, "commit", "-q", "-m", "Back to 1.0.12's release files")
    mid = (1, osv_json(("GHSA-mid0-0000-0000", "braces", "3.0.3", f"{RELEASE_DAY}T12:00:00Z")))
    _kept_stops(root, origin, values, mid)


def _not_on_starter_main(root: Path) -> None:
    """starter/main moves to a commit that does not hold the project's starter commit, as for a
    clone of a release branch's test tag: only a tag can prove the starter commit then."""
    tree = git(root, "rev-parse", "starter/main^{tree}").strip()
    other = git(root, "commit-tree", tree, "-m", "Another starter history").strip()
    git(root, "update-ref", "refs/remotes/starter/main", other)


def _tagged_fresh(tmp_path, tag: str = f"v{RELEASE}-rc1") -> tuple[Path, Path, dict]:
    root, origin, values = starter_at_release(tmp_path)
    starter_commit = git(root, "rev-parse", "starter/main").strip()
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0
    git(root, "tag", tag, starter_commit)
    _not_on_starter_main(root)
    return root, origin, values


def test_a_tag_that_the_starter_repository_has_proves_the_starter_commit(tmp_path):
    # The remote `starter` is the clone itself here, so ls-remote finds the tag on the commit.
    root, origin, values = _tagged_fresh(tmp_path)
    run = FakeRun(answers())
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("First push")) == 0, lines
    assert any(call["command"][:3] == ["git", "ls-remote", "--tags"] for call in run.calls)
    assert len(pushes(run)) == 1 and f"({RELEASE}, {RELEASE_DAY})" in "\n".join(lines)


@pytest.mark.parametrize("listed", [(0, ""), (128, "fatal: unable to access")],
                         ids=["not-on-the-starter", "unreachable"])
def test_a_starter_commit_the_starter_does_not_hold_stops_with_that_reason(tmp_path, listed):
    root, origin, values = _tagged_fresh(tmp_path)
    run = FakeRun(answers(more={("git", "ls-remote", "--tags"): listed}))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("First push")) == 2, lines
    assert pushes(run) == [] and created(run) == []
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert stop.startswith(AUDIT_STOP) and "is not the starter's" in stop, stop
    assert "cannot be reached" in stop


@pytest.mark.parametrize("record", ["not json", "{}", '{"starter_commit": "abc"}',
                                    json.dumps({"starter_commit": "0" * 40})],
                         ids=["not-json", "none", "short", "unknown-commit"])
def test_a_record_without_a_readable_starter_commit_stops(tmp_path, monkeypatch, record):
    monkeypatch.setattr(fh, "record_text", lambda root: record + "\n")
    _stops(tmp_path, FakeRun(answers()), AUDIT_STOP + na.NO_RECORD)


def test_release_files_that_differ_from_the_starter_commit_stop(tmp_path, monkeypatch):
    """A record that names another starter commit (one with other release files)."""
    root, origin, values = starter_at_release(tmp_path)
    starter_commit = git(root, "rev-parse", "starter/main").strip()
    older = git(root, "rev-parse", f"{starter_commit}^").strip()     # before the release files
    monkeypatch.setattr(fh, "record_text",
                        lambda root: json.dumps({"starter_commit": older}) + "\n")
    run = FakeRun(answers())
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages(*FIRST_THREE)) == 2, lines
    assert f"{AUDIT_STOP}{na.FILES_DIFFER}" in "\n".join(lines), lines
    assert pushes(run) == []


def test_the_ci_stage_never_reads_the_release_from_origin_main(tmp_path):
    """Probe P2: after the push origin/main is the project's own. With no starter/main the CI
    stage cannot prove the starter commit, says so and stops."""
    code, lines, run = _ci(tmp_path, CI_LOG_AUDIT, before_ci=lambda root: git(
        root, "update-ref", "-d", "refs/remotes/starter/main"))
    assert code == 2, lines
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert stop.startswith("Stopped: the first CI run did not pass") and \
        "is not the starter's" in stop, stop
    assert "Summary" not in lines


def test_an_issue_that_cannot_be_opened_at_the_ci_stage_does_not_say_nothing_was_pushed(
        tmp_path):
    code, lines, run = _ci(tmp_path, CI_LOG_AUDIT, issue_create=[(0, f"{ISSUE_URL}\n"),
                                                                 (1, "HTTP 502")])
    assert code == 2, lines
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert "nothing was pushed" not in stop and fp.CI_ISSUE_AFTER in stop, stop


# --- #440 review S1: only the gate's fail code, and every result line read

@pytest.mark.parametrize("code", [1, 124, 130])
def test_a_gate_that_ended_with_another_code_stops(tmp_path, code):
    run = FakeRun(answers())
    run.answers[("make", "check")] = (code, GATE_ONLY_AUDIT)
    _stops(tmp_path, run)


@pytest.mark.parametrize("gate", [
    GATE_ONLY_AUDIT.replace("pass     lint (5 ms)", "error    lint (5 ms)"),
    GATE_ONLY_AUDIT.replace("pass     lint (5 ms)", "timeout  lint (5 ms)"),
    GATE_ONLY_AUDIT.replace("pass     lint (5 ms)", "fail     lint (5 ms) and more"),
    GATE_ONLY_AUDIT.replace("pass     lint (5 ms)", "\x1b[31mfail\x1b[0m     lint (5 ms)"),
    GATE_ONLY_AUDIT.replace("pass     lint (5 ms)\n", ""),
    GATE_ONLY_AUDIT.replace("pass     secret_scan (3 ms)\n", ""),
    GATE_ONLY_AUDIT + "\npass     dep_audit (9 ms)",
    GATE_ONLY_AUDIT + "\n\x1b[31mfail\x1b[0m     routing (5 ms)",
    GATE_ONLY_AUDIT + "\n fail     routing (5 ms)",
    GATE_ONLY_AUDIT + "\nfail\trouting (5 ms)",
    GATE_ONLY_AUDIT + "\nFail  progress",
    GATE_ONLY_AUDIT + "\nerror: progress failed",
], ids=["error", "timeout", "trailing", "colour", "no-lint", "no-secret-scan", "two-results",
        "optional-colour", "optional-blank", "optional-tab", "no-time", "error-word"])
def test_a_result_line_not_read_or_a_step_missing_stops(tmp_path, gate):
    _stops(tmp_path, FakeRun(answers(gate=gate)))


def test_the_gates_own_output_lines_are_read_as_it_prints_them():
    import check
    results = [check.StepResult("secret_scan", "pass", "", 3),
               check.StepResult("routing", "not_run", "", 17, why="optional: none yet"),
               check.StepResult("dep_audit", "fail", "x", 9),
               check.StepResult("lint", "pass", "", 5),
               check.StepResult("typecheck", "skipped", "", 1),
               check.StepResult("test", "pass", "", 12)]
    lines = [f"{r.result.replace('_', ' '):<8} {r.step}{f' ({r.why})' if r.why else ''} "
             f"({r.duration_ms} ms)" for r in results]
    found = na.gate_results("\n".join(lines))
    assert found == {"secret_scan": "pass", "routing": "not run", "dep_audit": "fail",
                     "lint": "pass", "typecheck": "skipped", "test": "pass"}
    assert na.audit_only(found)


# --- #440 review S3: names in the issue are code; odd characters stop

def test_the_issue_puts_ids_and_packages_in_code():
    found = na.read_scan(osv_json(("GHSA-aaaa-bbbb-cccc", "@types/node", "20.1.0", NEW)))
    made = na.Release(RELEASE, datetime.date.fromisoformat(RELEASE_DAY))
    title, body = na.issue_title(found), na.issue_body(made, found)
    assert title == "Package audit: `GHSA-aaaa-bbbb-cccc` (`@types/node`)"
    assert "| `@types/node` | `20.1.0` |" in body and "[`GHSA-aaaa-bbbb-cccc`]" in body


@pytest.mark.parametrize(("ident", "name", "version"), [
    ("GHSA-x", "a|b", "1.0.0"), ("GHSA-x", "a`b", "1.0.0"), ("GHSA|x", "a", "1.0.0"),
    ("GHSA-x", "a", "1.0.0 | x"), ("GHSA-x", "a\nb", "1.0.0"), ("", "a", "1.0.0")])
def test_a_scan_with_characters_that_do_not_belong_is_not_read(ident, name, version):
    assert na.read_scan(osv_json((ident, name, version, NEW))) is None


# --- #440 review S4: HEAD or main moving between the gate and the push

def _move_head(root: Path) -> None:
    git(root, "commit", "-q", "--allow-empty", "-m", "Another commit")


def _move_main(root: Path) -> None:
    git(root, "checkout", "-q", "-b", "elsewhere")
    tree = git(root, "rev-parse", "HEAD^{tree}").strip()
    other = git(root, "commit-tree", tree, "-p", "HEAD", "-m", "Moved main").strip()
    git(root, "update-ref", "refs/heads/main", other)


def _detach(root: Path) -> None:
    git(root, "checkout", "-q", "--detach")


class MovesWhileTheGateRuns(FakeRun):
    def __init__(self, answers_, move):
        super().__init__(answers_)
        self.move = move

    def __call__(self, command, cwd, **kwargs):
        if command == ["make", "check"]:
            self.move(cwd)
        return super().__call__(command, cwd, **kwargs)


@pytest.mark.parametrize("move", [_move_head, _move_main, _detach],
                         ids=["head", "main", "detached"])
def test_head_or_main_moving_while_the_gate_ran_stops(tmp_path, move):
    # A new commit on HEAD is no longer HEAD alone: that stop comes first (fix round 3).
    words = AUDIT_STOP + na.NOT_ALONE if move is _move_head else MOVED
    _stops(tmp_path, MovesWhileTheGateRuns(answers(), move), words)


# --- #440 fix round 3 (rereview 2): HEAD is set-up's root alone, and the recorded commit is the
# starter's current release

MID = (1, osv_json(("GHSA-mid0-0000-0000", "braces", "3.0.3", f"{RELEASE_DAY}T12:00:00Z")))


def _first_commit_made(tmp_path) -> tuple[Path, Path, dict, str]:
    """Set-up's fresh first commit, from a starter whose main is 1.0.12 then 1.0.13; and the
    1.0.12 commit."""
    root, origin, values = starter_at_release(tmp_path, older=True)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0
    return root, origin, values, git(root, "rev-parse", "starter/main~1").strip()


def _as_release_12(root: Path, older: str) -> None:
    """The record names the 1.0.12 commit and both release files are its own."""
    write(root / ".factory/installed.json", json.dumps({"starter_commit": older}) + "\n")
    git(root, "checkout", older, "--", "factory/VERSION", "factory/CHANGELOG.md")
    git(root, "add", "-A")


def _push_stops(root, origin, values, reason: str) -> None:
    run = FakeRun(answers(scan=MID))
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("First push")) == 2, lines
    assert pushes(run) == [] and created(run) == []
    assert git(origin, "branch", "--list").strip() == ""
    assert f"{AUDIT_STOP}{reason}" in "\n".join(lines), lines
    assert not any(call["command"][:2] == ["sh", "-c"] for call in run.calls)


def test_the_rereview2_probe_an_amended_root_naming_an_older_release_stops(tmp_path):
    """Probe A: still one root commit, but amended to name 1.0.12 and hold its files."""
    root, origin, values, older = _first_commit_made(tmp_path)
    _as_release_12(root, older)
    git(root, "commit", "-q", "--amend", "--no-edit")
    assert git(root, "rev-list", "--count", "HEAD").strip() == "1"
    _push_stops(root, origin, values,
                na.NOT_CURRENT.format(record=".factory/installed.json", version="1.0.12",
                                      current=RELEASE))


def test_the_rereview2_probe_a_forged_root_merged_in_stops(tmp_path):
    """Probe C3: a forged orphan root (1.0.12) is the first parent, set-up's commit is merged
    in with -s ours, and main is moved to the merge."""
    root, origin, values, older = _first_commit_made(tmp_path)
    real = git(root, "rev-parse", "HEAD").strip()
    git(root, "checkout", "-q", "--orphan", "forged")
    _as_release_12(root, older)
    git(root, "commit", "-q", "-m", "Start demo from the factory starter\n\nRefs #1")
    git(root, "merge", "-q", "-s", "ours", "--allow-unrelated-histories", "-m", "Merge", real)
    git(root, "checkout", "-q", "-B", "main")
    git(root, "branch", "-q", "-D", "forged")
    _push_stops(root, origin, values, na.NOT_ALONE)


def test_a_recorded_commit_that_is_an_older_release_stops(tmp_path):
    """The starter made 1.0.14 after the clone: set-up's own commit names 1.0.13, which is no
    longer the starter's current release, so set-up stops as before #440 (it fails closed)."""
    root, origin, values = starter_at_release(tmp_path)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0
    git(root, "checkout", "-q", "-b", "later", "starter/main")
    write(root / "factory/VERSION", "1.0.14\n")
    git(root, "commit", "-q", "-am", "Release 1.0.14")
    git(root, "update-ref", "refs/remotes/starter/main", "HEAD")
    git(root, "checkout", "-q", "main")
    git(root, "branch", "-q", "-D", "later")
    _push_stops(root, origin, values,
                na.NOT_CURRENT.format(record=".factory/installed.json", version=RELEASE,
                                      current="1.0.14"))


def test_a_release_tag_alone_does_not_prove_the_starter_commit(tmp_path):
    """Only a test tag stands in for starter/main: an older release's own tag would prove an
    older release."""
    root, origin, values = _tagged_fresh(tmp_path, tag=f"v{RELEASE}")
    _push_stops(root, origin, values, "the starter commit recorded in .factory/installed.json (")
