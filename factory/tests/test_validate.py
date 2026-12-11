import json
import os
import subprocess
from pathlib import Path

import pytest

import machine_record
import setups
import validate
from gate_helpers import git

ROOT = Path(__file__).resolve().parents[2]
SPEC = "# Feature\n\n## Acceptance points\n\n- [ ] It works.\n"
CONFIG = {"BASE_REF": "main", "SPEC_DIR": "docs/specs"}


def passing(root):
    return 0, ""


def failing(root):
    return 2, "== test failed ==\nbroken-thing"


def branch(repo, specs=("a.md",)):
    """A feature branch with one changed file, and spec files committed on main."""
    (repo / "docs" / "specs").mkdir(parents=True)
    for number, name in enumerate(specs, 1):
        (repo / "docs" / "specs" / name).write_text(SPEC.replace("Feature", name))
        git(repo, "add", "-A")
        day = f"2026-01-0{number}T00:00:00"      # each spec is committed one day after the last
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"Spec {name}",
                        "-m", "Step: P1-S1"], check=True,
                       env={**os.environ, "GIT_AUTHOR_DATE": day, "GIT_COMMITTER_DATE": day})
    git(repo, "checkout", "-q", "-b", "feature/login")
    (repo / "a.txt").write_text('API_KEY = "abc"\n')


def prepare(repo, capsys, gate=passing, spec=None, body="", environ=None):
    code = validate.prepare(repo, CONFIG, "t1", spec, body, gate, environ or {})
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def folder(repo):
    return repo / ".factory" / "reports" / "t1-validate"


def test_a_spec_given_as_an_argument_wins(repo, capsys):
    branch(repo, ("a.md", "b.md"))
    code, out, _ = prepare(repo, capsys, spec="docs/specs/a.md")
    assert code == 0
    assert "spec: docs/specs/a.md (given)" in out
    assert "a.md" in (folder(repo) / "spec.md").read_text()


def test_a_given_spec_that_does_not_exist_is_an_error(repo, capsys):
    branch(repo)
    code, _, err = prepare(repo, capsys, spec="docs/specs/nope.md")
    assert code == 2
    assert "spec not found: docs/specs/nope.md" in err


def test_the_spec_linked_from_the_task_comes_second(repo, capsys):
    branch(repo, ("a.md", "b.md"))
    body = ("## What to build\n\nx\n\n## Spec\n\nSee docs/specs/a.md\n\n"
            "## Notes\n\ndocs/specs/b.md\n")
    code, out, _ = prepare(repo, capsys, body=body)
    assert code == 0
    assert "spec: docs/specs/a.md (linked from the task)" in out


def test_a_task_can_be_its_own_spec(repo, capsys):
    branch(repo)
    body = "## Acceptance points\n\n- [ ] From the issue.\n\n## Spec\n\nThis issue is the spec.\n"
    code, out, _ = prepare(repo, capsys, body=body)
    assert code == 0
    assert "spec: the task itself" in out
    assert "From the issue." in (folder(repo) / "spec.md").read_text()


def test_a_task_link_outside_the_repository_is_ignored(repo, capsys):
    branch(repo)
    (repo.parent / "outside.md").write_text("# Not ours\n")
    body = "## Spec\n\n../outside.md\n"
    code, out, _ = prepare(repo, capsys, body=body)
    assert code == 0
    assert "spec: docs/specs/a.md (newest in docs/specs)" in out


def test_the_newest_spec_in_the_folder_comes_third(repo, capsys):
    branch(repo, ("zz-old.md", "aa-new.md"))
    code, out, _ = prepare(repo, capsys)
    assert code == 0
    assert "spec: docs/specs/aa-new.md (newest in docs/specs)" in out


def test_no_spec_gives_the_spec_checker_a_warning_and_leaves_it_out_of_the_run(repo, capsys):
    git(repo, "checkout", "-q", "-b", "feature/login")
    (repo / "a.txt").write_text("changed\n")
    code, out, _ = prepare(repo, capsys)
    assert code == 0
    assert "spec: none found" in out
    assert "run: security test architecture" in out
    saved = json.loads((folder(repo) / "spec.json").read_text())
    assert (saved["verdict"], saved["findings"][0]["issue"]) == ("WARN", "no spec")


def test_prepare_stops_when_the_gate_fails_and_spends_nothing(repo, capsys):
    branch(repo)
    code, out, err = prepare(repo, capsys, gate=failing)
    assert code == 2
    assert "No checker ran" in err and "broken-thing" in err
    assert not (folder(repo) / "change.diff").exists()
    assert "gate failed" in (repo / ".factory" / "reports" / "t1-validate.md").read_text()
    event = json.loads((repo / ".factory" / "log" / "events.jsonl").read_text().splitlines()[-1])
    assert event["data"] == {"gate": "fail", "spec_found": False, "checkers": {}}


def test_the_change_is_taken_from_where_the_branch_left_main(repo, capsys):
    branch(repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "First", "-m", "Step: P1-S1")
    (repo / "a.txt").write_text('API_KEY = "abc"\nsecond = 2\n')     # not committed yet
    code, out, _ = prepare(repo, capsys)
    assert code == 0
    change = (folder(repo) / "change.diff").read_text()
    assert '+API_KEY = "abc"' in change and "+second = 2" in change
    assert "Spec a.md" not in change
    run = json.loads((folder(repo) / "input.json").read_text())["run"]
    assert run == [name for name in validate.NAMES if name != "docs"]     # no docs files here


def test_nothing_changed_means_nothing_to_check(repo, capsys):
    (repo / "docs" / "specs").mkdir(parents=True)
    git(repo, "checkout", "-q", "-b", "feature/login")
    code, _, err = prepare(repo, capsys)
    assert code == 2
    assert "Nothing to check" in err


def test_collect_reads_the_saved_answer_and_drops_what_is_not_in_the_change(repo, capsys):
    branch(repo)
    prepare(repo, capsys)
    findings = [
        {"severity": "high", "file": "a.txt", "line": 1, "issue": "a key",
         "evidence": 'API_KEY = "abc"'},
        {"severity": "high", "file": "a.txt", "line": 9, "issue": "made up",
         "evidence": "rm -rf /"},
    ]
    answer = json.dumps({"validator": "security", "verdict": "FAIL", "findings": findings})
    (folder(repo) / "security.raw.txt").write_text("Report:\n```json\n" + answer + "\n```\n")
    assert validate.collect(repo, "t1", "security", None) == 0
    assert "collected security: FAIL, 1 finding(s), 1 dropped" in capsys.readouterr().out
    saved = json.loads((folder(repo) / "security.json").read_text())
    assert [finding["issue"] for finding in saved["findings"]] == ["a key"]


def test_collect_refuses_a_name_that_is_not_a_checker(repo, capsys):
    branch(repo)
    prepare(repo, capsys)
    assert validate.collect(repo, "t1", "style", None) == 2
    assert "style" in capsys.readouterr().err


def save(repo, checker, verdict, findings=()):
    data = {"validator": checker, "verdict": verdict, "findings": list(findings), "dropped": 0,
            "problem": "", "valid": True}
    (folder(repo) / f"{checker}.json").write_text(json.dumps(data))


FINDING = {"severity": "high", "file": "a.txt", "line": 1, "issue": "SECRET-ISSUE-TEXT",
           "evidence": 'API_KEY = "abc"'}


def test_the_report_is_written_and_the_exit_code_is_0_even_when_every_checker_fails(repo, capsys):
    branch(repo)
    prepare(repo, capsys)
    for checker in validate.NAMES:
        save(repo, checker, "FAIL", [FINDING])
    assert validate.report(repo, "t1", {}) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 6
    assert out[0].startswith("validate t1: gate pass")
    assert out[1].split()[:2] == ["spec", "FAIL"]
    text = (repo / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "does not block" in text
    assert "SECRET-ISSUE-TEXT" in text and 'API_KEY = "abc"' in text


def test_a_checker_that_did_not_run_is_shown_as_a_warning(repo, capsys):
    branch(repo)
    prepare(repo, capsys)
    save(repo, "spec", "PASS")
    assert validate.report(repo, "t1", {}) == 0
    out = capsys.readouterr().out
    assert "security     WARN" in out and "did not run" in out


def test_the_event_holds_verdicts_and_counts_but_no_text(repo, capsys):
    branch(repo)
    prepare(repo, capsys)
    save(repo, "spec", "PASS")
    save(repo, "security", "FAIL", [FINDING])
    validate.report(repo, "t1", {"FACTORY_TASK_ID": "42"})
    log = (repo / ".factory" / "log" / "events.jsonl").read_text()
    event = json.loads(log.splitlines()[-1])
    assert (event["event"], event["task_id"]) == ("validate_result", "42")
    assert event["data"]["gate"] == "pass" and event["data"]["spec_found"] is True
    assert event["data"]["checkers"]["security"] == {
        "verdict": "FAIL", "high": 1, "medium": 0, "low": 0, "dropped": 0, "valid": True}
    assert event["data"]["checkers"]["test"]["valid"] is False
    assert "SECRET-ISSUE-TEXT" not in log and "API_KEY" not in log


def test_the_task_name_is_made_safe_for_a_file_name(repo):
    git(repo, "checkout", "-q", "-b", "feature/login")
    assert validate.task_name(None, {}, repo) == "feature-login"
    assert validate.task_name("../../x y", {}, repo) == "x-y"
    assert validate.task_name(None, {"FACTORY_TASK_ID": "42"}, repo) == "42"


@pytest.mark.parametrize("word", ["validate.sh prepare", "validate.sh collect",
                                  "validate.sh report", ".raw.txt", "read-only",
                                  "does not block"])
def test_the_skill_text_names_the_steps(word):
    assert word in (ROOT / "factory" / "validators" / "validate.md").read_text()


def recorded(repo, *keys):
    machine_record.save(repo, machine_record.Record(setups=keys))


def first_setup(repo):
    return json.loads((folder(repo) / "input.json").read_text())["first_setup"]


def test_prepare_records_the_first_reviewer_as_the_setup_named_in_the_shell(repo, capsys):
    branch(repo)
    recorded(repo, "claude-code")
    assert prepare(repo, capsys, environ={"FACTORY_SETUP": "qwen-code"})[0] == 0
    assert first_setup(repo) == "qwen-code"


def test_without_a_name_in_the_shell_the_first_reviewer_is_the_last_setup_installed(repo, capsys):
    branch(repo)
    recorded(repo, "claude-code", "qwen-code")
    assert prepare(repo, capsys)[0] == 0
    assert first_setup(repo) == "qwen-code"


def test_with_no_record_the_first_reviewer_is_claude_code(repo, capsys):
    branch(repo)
    assert prepare(repo, capsys)[0] == 0
    assert first_setup(repo) == "claude-code"


def test_a_record_that_cannot_be_read_does_not_stop_the_checkers(repo, capsys):
    branch(repo)
    (repo / ".factory").mkdir(exist_ok=True)
    (repo / machine_record.FILE).write_text("{not json")
    code, out, err = prepare(repo, capsys)
    assert code == 0 and "Traceback" not in err
    assert first_setup(repo) == "claude-code"


@pytest.mark.parametrize("named, keys, expected", [
    ("no-such-setup", ("qwen-code",), "qwen-code"),      # a word that is no setup is passed over
    ("", ("qwen-code", "a-setup-that-is-gone"), "qwen-code"),
    ("no-such-setup", (), "claude-code"),
])
def test_only_a_setup_of_the_list_is_recorded_as_the_first_reviewer(repo, named, keys, expected):
    recorded(repo, *keys)
    known = ("claude-code", "qwen-code", "codex")
    assert validate.first_setup(repo, {"FACTORY_SETUP": named}, known) == expected


def test_the_list_of_setups_falls_back_to_the_default_when_it_cannot_be_read(tmp_path):
    folder_of_setups = tmp_path / "factory" / "ai-tools"
    assert validate.known_setups(tmp_path) == (setups.DEFAULT,)          # no file
    folder_of_setups.mkdir(parents=True)
    (folder_of_setups / "setups.yaml").write_text("setups: [this is not a list of setups\n")
    assert validate.known_setups(tmp_path) == (setups.DEFAULT,)          # a broken file


def test_the_list_of_setups_is_the_keys_of_the_real_file():
    assert validate.known_setups(Path(__file__).resolve().parents[2]) == tuple(
        setups.needs(Path(__file__).resolve().parents[2]))


def test_prepare_gives_the_spec_checker_every_spec_and_the_docs_checker_the_docs(repo, capsys):
    branch(repo, specs=("a.md", "b.md"))
    (repo / "README.md").write_text("# App\n\nThe key is abc.\n")
    (repo / "docs" / "guides").mkdir(parents=True)
    (repo / "docs" / "guides" / "use.md").write_text("Run make dev.\n")
    code, out, _ = prepare(repo, capsys)
    assert code == 0 and "docs" in out.split("run: ")[1].splitlines()[0]
    specs = (folder(repo) / "specs.md").read_text()
    assert "### docs/specs/a.md" in specs and "### docs/specs/b.md" in specs
    docs = (folder(repo) / "docs.md").read_text()
    assert "### README.md" in docs and "### docs/guides/use.md" in docs
    assert "docs/specs" not in docs
    findings = [{"severity": "high", "file": "README.md", "line": 3, "issue": "untrue",
                 "evidence": quote} for quote in ("The key is abc.", "The key is xyz.")]
    answer = json.dumps({"validator": "docs", "verdict": "FAIL", "findings": findings})
    (folder(repo) / "docs.raw.txt").write_text(answer)
    assert validate.collect(repo, "t1", "docs", None) == 0
    saved = json.loads((folder(repo) / "docs.json").read_text())
    assert [f["evidence"] for f in saved["findings"]] == ["The key is abc."]
    assert saved["dropped"] == 1


def test_no_docs_files_give_the_docs_checker_a_warning_and_leave_it_out_of_the_run(repo, capsys):
    branch(repo)        # the test repository has no README.md and no docs/guides
    code, out, _ = prepare(repo, capsys)
    assert code == 0
    assert "docs" not in out.split("run: ")[1].splitlines()[0].split()
    saved = json.loads((folder(repo) / "docs.json").read_text())
    assert (saved["verdict"], saved["problem"]) == ("WARN", "no docs files")
