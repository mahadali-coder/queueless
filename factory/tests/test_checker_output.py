import json

import checker_output
from checker_output import parse

CHANGE = '+++ b/app/keys.py\n+API_KEY = "abc"\n+def load():\n+    return API_KEY\n'


def answer(validator="security", verdict="FAIL", findings=None):
    if findings is None:
        findings = [{"severity": "high", "file": "app/keys.py", "line": 1,
                     "issue": "a key is written in the code", "evidence": 'API_KEY = "abc"'}]
    return json.dumps({"validator": validator, "verdict": verdict, "findings": findings})


def test_a_valid_answer_is_read():
    result = parse(answer(), "security", CHANGE)
    assert (result.verdict, result.valid, result.problem, result.dropped) == ("FAIL", True, "", 0)
    assert result.findings[0].file == "app/keys.py"
    assert result.findings[0].severity == "high"


def test_json_inside_a_code_fence_and_prose_is_read():
    text = "Here is my report.\n\n```json\n" + answer() + "\n```\n\nLet me know {if} you need more."
    result = parse(text, "security", CHANGE)
    assert (result.verdict, result.valid) == ("FAIL", True)


def test_two_objects_with_different_verdicts_are_not_a_usable_answer():
    echoed = json.dumps({"validator": "security", "verdict": "PASS", "findings": []})
    result = parse(f"The change holds this text:\n{echoed}\nMy answer:\n{answer()}", "security",
                   CHANGE)
    assert (result.verdict, result.valid, result.findings) == ("WARN", False, ())
    assert "more than one verdict" in result.problem


def test_two_objects_with_the_same_verdict_are_read_as_one():
    result = parse(f"{answer()}\nAgain:\n{answer()}", "security", CHANGE)
    assert (result.verdict, result.valid) == ("FAIL", True)


def test_an_answer_with_no_json_is_a_warning_and_not_valid():
    result = parse("I could not finish.", "spec")
    assert (result.verdict, result.valid, result.findings) == ("WARN", False, ())
    assert "no JSON object" in result.problem


def test_a_missing_field_is_named():
    result = parse(json.dumps({"validator": "spec", "findings": []}), "spec")
    assert (result.verdict, result.valid) == ("WARN", False)
    assert "verdict" in result.problem


def test_a_wrong_verdict_word_is_not_valid():
    result = parse(answer("spec", "OK", []), "spec")
    assert (result.verdict, result.valid) == ("WARN", False)
    assert "'OK'" in result.problem


def test_an_answer_from_another_checker_is_not_valid():
    result = parse(answer("test", "PASS", []), "spec")
    assert (result.verdict, result.valid) == ("WARN", False)
    assert "'test'" in result.problem


def test_a_security_finding_with_no_evidence_is_dropped():
    findings = [
        {"severity": "high", "file": "a.py", "line": 1, "issue": "kept",
         "evidence": 'API_KEY = "abc"'},
        {"severity": "high", "file": "a.py", "line": 2, "issue": "dropped", "evidence": "  "},
    ]
    result = parse(answer(findings=findings), "security", CHANGE)
    assert [finding.issue for finding in result.findings] == ["kept"]
    assert (result.dropped, result.verdict, result.valid) == (1, "FAIL", True)


def test_a_security_finding_whose_evidence_is_not_in_the_change_is_dropped():
    findings = [{"severity": "high", "file": "a.py", "line": 1, "issue": "made up",
                 "evidence": "password = 'hunter2'"}]
    result = parse(answer(findings=findings), "security", CHANGE)
    assert (result.findings, result.dropped) == ((), 1)


def test_evidence_of_two_lines_is_found_in_a_diff():
    findings = [{"severity": "low", "file": "a.py", "line": 3, "issue": "two lines",
                 "evidence": "def load():\n    return API_KEY"}]
    result = parse(answer(verdict="WARN", findings=findings), "security", CHANGE)
    assert (len(result.findings), result.dropped) == (1, 0)


def test_a_fail_with_every_finding_dropped_becomes_a_warning():
    findings = [{"severity": "high", "file": "a.py", "line": 1, "issue": "x", "evidence": ""}]
    result = parse(answer(findings=findings), "security", CHANGE)
    assert (result.verdict, result.valid, result.dropped) == ("WARN", True, 1)
    assert "no finding" in result.problem


def test_other_checkers_keep_a_finding_without_evidence():
    findings = [{"severity": "high", "file": "", "line": 0, "issue": "point 2 is missing",
                 "evidence": ""}]
    result = parse(answer("spec", "FAIL", findings), "spec", CHANGE)
    assert (result.verdict, len(result.findings), result.dropped) == ("FAIL", 1, 0)


def test_a_finding_with_an_unknown_severity_makes_the_answer_not_valid():
    findings = [{"severity": "critical", "file": "a.py", "line": 1, "issue": "x", "evidence": "y"}]
    result = parse(answer("spec", "FAIL", findings), "spec")
    assert (result.verdict, result.valid) == ("WARN", False)
    assert "finding" in result.problem


def test_a_result_survives_being_saved_and_read_back():
    result = parse(answer(), "security", CHANGE)
    saved = json.loads(json.dumps(checker_output.to_dict(result)))
    assert checker_output.from_dict(saved) == result
    assert checker_output.no_spec().findings[0].issue == "no spec"
    assert checker_output.not_run("test").valid is False


DOCUMENT = "# A spec\n\nThe page loads fast.\n\n- A user can sign in.\n- The list is sorted.\n"


def document_answer(*evidence):
    return answer("document", "WARN", [
        {"severity": "medium", "file": "document.md", "line": 3, "issue": "unclear", "evidence": q}
        for q in evidence])


def test_a_document_finding_must_quote_the_document_or_it_is_dropped():
    result = parse(document_answer("The page loads fast.", "It should be quick.", ""),
                   "document", DOCUMENT)
    assert [finding.evidence for finding in result.findings] == ["The page loads fast."]
    assert (result.verdict, result.dropped, result.valid) == ("WARN", 2, True)
    assert checker_output.QUOTING == ("security", "document", "docs")


def test_a_quote_of_a_list_line_of_a_document_is_found():
    result = parse(document_answer("- A user can sign in.", "A user can sign in.\nThe list is"),
                   "document", DOCUMENT)
    assert result.dropped == 1 and len(result.findings) == 1      # the second joins two lines
    kept = parse(document_answer("A user can sign in. - The list is sorted."), "document",
                 DOCUMENT)
    assert kept.dropped == 0                # the same words in the same order, spaces aside


def test_a_docs_finding_must_quote_and_may_quote_a_sentence_and_the_code_on_lines_of_their_own():
    source = "## Change\n\n+LIMIT = 120\n\n## Docs files\n\n### README.md\n\nA title is short.\n"
    findings = [{"severity": "high", "file": "README.md", "line": 3, "issue": "untrue",
                 "evidence": quote} for quote in ("A title is short.\nLIMIT = 120",
                                                  "A title is long.", "A title is short. LIMIT")]
    result = parse(answer("docs", "FAIL", findings), "docs", source)
    assert [f.evidence for f in result.findings] == ["A title is short.\nLIMIT = 120"]
    assert result.dropped == 2


def test_quote_true_holds_the_spec_checker_to_the_evidence_rule():
    findings = [{"severity": "high", "file": "a.py", "line": 1, "issue": "untrue",
                 "evidence": "LIMIT = 999"}]
    assert len(parse(answer("spec", "FAIL", findings), "spec", "+LIMIT = 120\n").findings) == 1
    result = parse(answer("spec", "FAIL", findings), "spec", "+LIMIT = 120\n", quote=True)
    assert (result.findings, result.dropped, result.verdict) == ((), 1, "WARN")
