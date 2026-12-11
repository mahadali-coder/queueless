"""The report with two reviewers in it. Nothing is started here: the answers are saved by hand."""
import json
from pathlib import Path

import pytest

import reviewers
import second_report
import setups
import validate
from checker_output import Finding
from review_helpers import CHECKERS, LOCAL_ENV, finding

ROOT = Path(__file__).resolve().parents[2]
CHANGE = ("diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-sample\n"
          '+API_KEY = "abc"\n'
          "diff --git a/old name.py b/old name.py\ndeleted file mode 100644\n"
          "--- a/old name.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone = 1\n")
FRIENDLY = ("This project keeps everything on your own machines. So the spec and security "
            "checks ran on your local model, not on a top frontier model.")


def seat(key, model=""):
    setup = setups.load(ROOT)[key]
    return reviewers.seat(setup, reviewers.model_setting(setup, model), None)


def save(folder, verdicts=None, findings=None, problems=None):
    """One reviewer's saved answers. `findings`: checker -> list of finding dicts."""
    folder.mkdir(parents=True, exist_ok=True)
    for checker in CHECKERS:
        problem = (problems or {}).get(checker, "")
        data = {"validator": checker, "verdict": (verdicts or {}).get(checker, "PASS"),
                "findings": (findings or {}).get(checker, []), "dropped": 0,
                "problem": problem, "valid": not problem}
        (folder / f"{checker}.json").write_text(json.dumps(data))


def folder(root):
    return root / ".factory" / "reports" / "t1-validate"


def first(root, setup="claude-code", **saved):
    """What /validate leaves behind."""
    save(folder(root), **saved)
    (folder(root) / "change.diff").write_text(CHANGE)
    info = {"task": "t1", "base": "abc123def4567890", "head": "h", "spec": "docs/specs/a.md",
            "rules": "r.md", "run": list(CHECKERS), "first_setup": setup}
    (folder(root) / "input.json").write_text(json.dumps(info))


def second(root, key="codex", state="fresh", first_setup="claude-code", model="", **saved):
    """What make cross-check leaves behind."""
    target = folder(root) / "second"
    save(target, **saved)
    (target / "change.diff").write_text(CHANGE)
    info = {"task": "t1", "base": "abc123def4567890", "head": "h", "spec": "docs/specs/a.md",
            "rules": "r.md", "first": state, "seat": reviewers.seat_data(seat(key, model)),
            "first_seat": reviewers.seat_data(seat(first_setup)) if state == "fresh" else None}
    (target / "input.json").write_text(json.dumps(info))


def write(root, capsys):
    assert second_report.write(root, "t1", {}) == 0
    return (root / ".factory" / "reports" / "t1-validate.md").read_text(), capsys.readouterr().out


def part(text, heading):
    """The lines under one `## ` heading."""
    return validate.section(text, heading)


def test_a_second_review_saved_before_the_mark_existed_reads_as_finished(tmp_path, capsys):
    first(tmp_path)
    second(tmp_path)
    assert "finished" not in json.loads((folder(tmp_path) / "second" / "input.json").read_text())
    text, out = write(tmp_path, capsys)
    assert "not finished" not in text + out


def test_an_unfinished_second_review_says_so_in_plain_words_in_both_forms(tmp_path, capsys):
    for with_first in (True, False):
        if with_first:
            first(tmp_path)
        second(tmp_path, state="fresh" if with_first else "missing")
        path = folder(tmp_path) / "second" / "input.json"
        info = json.loads(path.read_text())
        path.write_text(json.dumps({**info, "finished": False, "answered": 1}))
        text, out = write(tmp_path, capsys)
        assert "This second review is not finished" in text, with_first
        assert "1 of 5 checkers answered" in text and "1 of 5 checkers answered" in out


# --- the two columns ----------------------------------------------------------------------

def test_the_report_has_the_reviewers_the_line_and_two_columns(tmp_path, capsys):
    first(tmp_path, verdicts={"test": "WARN"})
    second(tmp_path, verdicts={"spec": "WARN", "test": "WARN", "architecture": "FAIL"},
           findings={"architecture": [finding("rule 1 is broken")]})
    text, _ = write(tmp_path, capsys)
    assert part(text, "## Reviewers").strip().splitlines() == [
        "- First: Claude Code, frontier model (`claude-code`)",
        "- Second: Codex, frontier model (`codex`)",
        "",
        "Cross-check by a different model family.",
        "",
        "| Checker | First | Second | Same? |",
        "|---|---|---|---|",
        "| spec | PASS | WARN | differs |",
        "| security | PASS | PASS | same |",
        "| test | WARN | WARN | same |",
        "| architecture | PASS | FAIL | differs |",
        "| docs | PASS | PASS | same |",
        "",
        second_report.NO_WINNER]


def test_no_verdict_is_merged_and_nobody_is_called_right(tmp_path, capsys):
    first(tmp_path)
    second(tmp_path, verdicts={"spec": "FAIL"}, findings={"spec": [finding()]})
    text, out = write(tmp_path, capsys)
    assert "does not say who is right" in text and "from either reviewer needs a fix" in text
    for word in ("Overall", "overall", "Final verdict", "Merged", "merged verdict"):
        assert word not in text + out


def test_a_checker_with_no_usable_answer_is_shown_as_that_and_not_compared(tmp_path, capsys):
    first(tmp_path, problems={"test": "this checker did not run"})
    second(tmp_path, problems={"spec": "no usable answer: the answer holds no JSON object"})
    text, _ = write(tmp_path, capsys)
    assert "| spec | PASS | no answer | - |" in text
    assert "| test | no answer | PASS | - |" in text
    assert "no usable answer: the answer holds no JSON object" in text      # the reason is kept


# --- the same finding, or not ----------------------------------------------------------------

def one(file="a.py", line=10):
    return Finding("high", file, line, "issue", "quote")


@pytest.mark.parametrize("a, b, same", [
    (("security", one()), ("security", one()), True),
    (("security", one(line=10)), ("security", one(line=13)), True),      # 3 lines apart
    (("security", one(line=13)), ("security", one(line=10)), True),
    (("security", one(line=10)), ("security", one(line=14)), False),     # 4 lines apart
    (("security", one()), ("test", one()), False),                       # another checker
    (("security", one("a.py")), ("security", one("b.py")), False),       # another file
    (("security", one("./src/a.py")), ("security", one("src/a.py")), True),
    (("security", one("a/src/a.py")), ("security", one("src/a.py")), True),   # diff path
    (("security", one("b/src/a.py")), ("security", one("a/src/a.py")), True),
    (("security", one("./a/src/a.py")), ("security", one("src/a.py")), True),
    (("security", one("ab/src/a.py")), ("security", one("src/a.py")), False),  # not a prefix
    (("security", one("c/src/a.py")), ("security", one("src/a.py")), False),
    (("security", one("a/a.py")), ("security", one("b/a.py")), True),         # one prefix only
    (("security", one(line=0)), ("security", one(line=0)), False),       # no line: unsure
    (("security", one(line=0)), ("security", one(line=2)), False),
    (("security", one("")), ("security", one("")), False),               # no file: unsure
])
def test_two_findings_are_the_same_when_the_checker_and_the_file_match_and_the_lines_are_near(
        a, b, same):
    assert second_report.SAME_LINES == 3
    assert second_report.same_finding(a[0], a[1], b[0], b[1]) is same


def test_where_they_differ_and_found_by_both_are_listed_with_their_quotes(tmp_path, capsys):
    first(tmp_path, verdicts={"security": "FAIL"}, findings={"security": [
        finding("FIRST-SAYS-A-KEY", line=1), finding("FIRST-ONLY", line=40, evidence="q-first")]})
    second(tmp_path, verdicts={"security": "FAIL", "test": "WARN"}, findings={
        "security": [finding("SECOND-SAYS-A-KEY", line=3, severity="medium")],
        "test": [finding("SECOND-ONLY", line=1, evidence="q-second")]})
    text, out = write(tmp_path, capsys)
    differ, both = part(text, "## Where they differ"), part(text, "## Found by both")
    assert "FIRST-ONLY" in differ and "q-first" in differ
    assert "SECOND-ONLY" in differ and "q-second" in differ
    assert differ.index("### Only the first reviewer") < differ.index("FIRST-ONLY") < (
        differ.index("### Only the second reviewer")) < differ.index("SECOND-ONLY")
    assert "SAYS-A-KEY" not in differ
    assert "FIRST-SAYS-A-KEY" in both and "SECOND-SAYS-A-KEY" in both
    assert 'API_KEY = "abc"' in both and "FIRST-ONLY" not in both and "SECOND-ONLY" not in both
    # A finding on the same file by another checker is not "the same" (test, line 1).
    assert out.splitlines()[-1] == "second reviewer `codex`: 1 finding(s) only it raised"


def test_one_finding_is_matched_with_one_finding_only(tmp_path, capsys):
    first(tmp_path, findings={"security": [finding("F1", line=10)]})
    second(tmp_path, findings={"security": [finding("S-FAR", line=13), finding("S-NEAR", line=11)]})
    text, out = write(tmp_path, capsys)
    both, differ = part(text, "## Found by both"), part(text, "## Where they differ")
    assert "F1" in both and "S-NEAR" in both and "S-FAR" in differ      # the nearest one
    assert "1 finding(s) only it raised" in out


def test_with_nothing_on_one_side_the_list_says_so(tmp_path, capsys):
    first(tmp_path)
    second(tmp_path)
    text, out = write(tmp_path, capsys)
    assert "Nothing: no finding was raised by one reviewer only." in part(
        text, "## Where they differ")
    assert "Nothing: no finding was raised by both." in part(text, "## Found by both")
    assert out.splitlines()[-1] == "second reviewer `codex`: 0 finding(s) only it raised"


def test_the_full_findings_of_each_reviewer_follow(tmp_path, capsys):
    first(tmp_path, findings={"spec": [finding("FIRST-SPEC")]})
    second(tmp_path, findings={"test": [finding("SECOND-TEST")]})
    text, _ = write(tmp_path, capsys)
    assert text.index("## Found by both") < text.index("## First reviewer") < (
        text.index("## Second reviewer"))
    assert "FIRST-SPEC" in part(text, "## First reviewer")
    assert "SECOND-TEST" in part(text, "## Second reviewer")
    assert "| Checker | Verdict | High | Medium | Low | Dropped | Note |" in part(
        text, "## Second reviewer")


def test_the_summary_is_the_six_lines_and_one_more(tmp_path, capsys):
    first(tmp_path)
    second(tmp_path, findings={"test": [finding("x"), finding("y", line=30)]})
    _, out = write(tmp_path, capsys)
    lines = out.splitlines()
    assert len(lines) == 7 and lines[0].startswith("validate t1: gate pass")
    assert lines[6] == "second reviewer `codex`: 2 finding(s) only it raised"


# --- findings that point at odd places ----------------------------------------------------------

def test_a_finding_whose_file_does_not_exist_is_shown_and_marked(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("x\n")
    first(tmp_path)
    second(tmp_path, findings={"security": [
        finding("REAL", file="a.txt"), finding("INVENTED", file="src/no_such_file.py"),
        finding("OUTSIDE", file="../../etc/passwd"), finding("ROOTED", file="/etc/passwd"),
        finding("DELETED", file="old name.py"), finding("NO-FILE", file="", line=0)]})
    text, _ = write(tmp_path, capsys)
    lines = {word: next(line for line in part(text, "## Where they differ").splitlines()
                        if word in line)
             for word in ("REAL", "INVENTED", "OUTSIDE", "ROOTED", "DELETED", "NO-FILE")}
    mark = second_report.NO_SUCH_FILE
    assert mark not in lines["REAL"] and mark not in lines["NO-FILE"]
    assert mark in lines["INVENTED"] and mark in lines["OUTSIDE"] and mark in lines["ROOTED"]
    assert mark not in lines["DELETED"]             # the change itself names that file
    assert "`old name.py:1`" in lines["DELETED"]    # a space in a path is shown as it is


def test_a_finding_text_cannot_break_the_layout_of_the_report(tmp_path, capsys):
    first(tmp_path)
    second(tmp_path, findings={"test": [finding("line one\n## Found by both\n| a | b |")]})
    text, _ = write(tmp_path, capsys)
    assert text.count("\n## Found by both\n") == 1
    assert "line one ## Found by both | a | b |" in text


# --- the friendly line ---------------------------------------------------------------------------

@pytest.mark.parametrize("first_setup, key, shown", [
    ("qwen-code", "qwen-code", True),               # fully open-weight
    ("qwen-code", "claude-code-local", True),
    ("qwen-code", "codex", False),                  # a frontier setup closes the gap
    ("claude-code", "qwen-code", False),
    ("claude-code", "codex", False),
])
def test_the_friendly_line_is_shown_when_no_reviewer_is_on_a_frontier_model(
        tmp_path, capsys, first_setup, key, shown):
    first(tmp_path, setup=first_setup)
    second(tmp_path, key=key, first_setup=first_setup)
    text, out = write(tmp_path, capsys)
    assert (f"> {FRIENDLY}" in text) is shown and (FRIENDLY in out) is shown
    if shown:
        assert text.index(FRIENDLY) < text.index("## Reviewers")       # at the top


@pytest.mark.parametrize("key, shown", [("qwen-code", True), ("codex", False)])
def test_the_second_reviewer_alone_gets_the_friendly_line_when_it_is_local(tmp_path, capsys,
                                                                          key, shown):
    second(tmp_path, key=key, state="missing")
    text, out = write(tmp_path, capsys)
    assert (f"> {FRIENDLY}" in text) is shown and (FRIENDLY in out) is shown
    assert "holds the second reviewer alone" in text and "## Reviewers" not in text
    assert out.splitlines()[0].startswith("cross-check t1: the second reviewer alone")


@pytest.mark.parametrize("setup, shown", [("qwen-code", True), ("claude-code-local", True),
                                          ("claude-code", False), (None, False)])
def test_validate_shows_the_friendly_line_for_a_local_first_reviewer(tmp_path, capsys, setup,
                                                                    shown):
    first(tmp_path, setup=setup)
    assert validate.report(tmp_path, "t1", {}) == 0
    out = capsys.readouterr().out.splitlines()
    text = (tmp_path / ".factory" / "reports" / "t1-validate.md").read_text()
    assert (f"> {FRIENDLY}" in text) is shown
    assert len(out) == (7 if shown else 6) and (out[-1] == FRIENDLY) is shown
    assert "Second reviewer" not in text and "## Reviewers" not in text


def test_the_friendly_line_does_not_need_the_local_file(tmp_path, capsys):
    first(tmp_path, setup="qwen-code")
    (tmp_path / ".factory" / "local.env").write_text(LOCAL_ENV + "LOCAL_FAMILY=family-a\n")
    assert validate.report(tmp_path, "t1", {}) == 0
    text = (tmp_path / ".factory" / "reports" / "t1-validate.md").read_text()
    assert FRIENDLY in text and "family-a" not in text and "marker" not in text


# --- /validate after a cross-check --------------------------------------------------------------

def test_the_report_of_validate_run_again_keeps_the_second_review_beside_the_first(tmp_path,
                                                                                  capsys):
    first(tmp_path)
    second(tmp_path, findings={"test": [finding("SECOND-TEST")]})
    assert validate.report(tmp_path, "t1", {"FACTORY_TASK_ID": "42"}) == 0
    out = capsys.readouterr().out.splitlines()
    text = (tmp_path / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "| Checker | First | Second | Same? |" in text and "SECOND-TEST" in text
    assert len(out) == 7 and out[6].startswith("second reviewer `codex`")
    log = (tmp_path / ".factory" / "log" / "events.jsonl").read_text().splitlines()
    assert json.loads(log[-1])["event"] == "validate_result"       # the first review's event
    assert "SECOND-TEST" not in "".join(log)


@pytest.mark.parametrize("state", ["stale", "missing"])
def test_validate_does_not_set_a_second_review_of_another_change_beside_its_own(tmp_path, capsys,
                                                                               state):
    first(tmp_path, verdicts={"spec": "WARN"})
    second(tmp_path, state=state, findings={"test": [finding("SECOND-TEST")]})
    assert validate.report(tmp_path, "t1", {}) == 0
    text = (tmp_path / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "SECOND-TEST" not in text and "## Reviewers" not in text
    assert "| spec | WARN |" in text and len(capsys.readouterr().out.splitlines()) == 6


def test_a_second_review_that_cannot_be_read_is_passed_over(tmp_path, capsys):
    first(tmp_path)
    (folder(tmp_path) / "second").mkdir()
    (folder(tmp_path) / "second" / "input.json").write_text("{not json")
    assert validate.report(tmp_path, "t1", {}) == 0
    assert len(capsys.readouterr().out.splitlines()) == 6
