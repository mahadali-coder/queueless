from pathlib import Path

import eval_cases
from gate_helpers import fake_key, git, run, settings
from spec_format import POINTS_HEADING

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "factory" / "evals" / "checkers"
SCAN = {"SECRET_SCAN_CMD": "gitleaks",
        "REQUIRED_STEPS": "lint typecheck test secret_scan dep_audit"}


def plant(repo, folder):
    """Commit a file with the made-up key in the given folder."""
    target = repo / folder
    target.mkdir(parents=True)
    (target / "change.diff").write_text(f'+AWS_ACCESS_KEY_ID = "{fake_key()}"\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Add a file", "-m", "Step: P1-S1")


def test_a_made_up_key_in_the_case_folder_passes_the_gate(capsys, repo, tmp_path):
    plant(repo, "factory/evals/checkers/cases/security-1")
    code, out, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 0
    assert "pass     secret_scan (" in out


def test_the_same_text_anywhere_else_still_fails(capsys, repo, tmp_path):
    plant(repo, "backend/settings")
    code, out, err = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2
    assert "fail     secret_scan (" in out
    assert "aws-access-token" in err


def test_a_lookalike_folder_still_fails(capsys, repo, tmp_path):
    plant(repo, "backend/factory/evals/checkers/cases/security-1")
    code, _, _ = run(capsys, repo, settings(tmp_path, **SCAN), "--full")
    assert code == 2


def test_the_cases_load_and_there_are_at_least_eighteen():
    cases = eval_cases.load_cases(FOLDER / "cases")
    assert len(cases) >= 18
    ids = {case.id for case in cases}
    assert {"architecture-4", "clean-5"} <= ids      # the reuse rule: one broken, one kept
    rules = (FOLDER / "architecture-rules.md").read_text(encoding="utf-8")
    assert rules.count("\n") == 4 and "already" in rules.splitlines()[3]
    assert "Twenty-four cases" in (FOLDER / "README.md").read_text(encoding="utf-8")
    assert len({case.id for case in cases}) == len(cases)


def test_the_layout_is_three_per_defect_kind_four_clean_and_a_quarter_held_out():
    cases = eval_cases.load_cases(FOLDER / "cases")
    assert eval_cases.check_layout(cases) == []
    held = [case for case in cases if case.heldout]
    assert len(held) == len(cases) // 4
    assert {case.kind for case in held} >= set(eval_cases.DEFECT_KINDS)


def test_a_wrong_layout_is_reported():
    cases = [case for case in eval_cases.load_cases(FOLDER / "cases") if case.kind != "clean"]
    problems = eval_cases.check_layout(cases)
    assert any("clean" in problem for problem in problems)
    assert any("held out" in problem for problem in problems)


def test_every_case_has_acceptance_points_and_a_change():
    for case in eval_cases.load_cases(FOLDER / "cases"):
        points = case.spec.split(POINTS_HEADING, 1)[-1].split("\n## ", 1)[0]
        assert POINTS_HEADING in case.spec and "\n- [ ] " in points, case.id
        assert "+++ " in case.change, case.id
        assert (case.kind == "clean") == (case.defect == ""), case.id


def test_a_checker_gets_the_spec_the_rules_and_the_change_in_one_text():
    cases = {case.id: case for case in eval_cases.load_cases(FOLDER / "cases")}
    text = eval_cases.case_input(cases["architecture-1"], "1. A rule.")
    assert text.index("## Spec") < text.index("## Architecture rules") < text.index("## Change")
    assert "1. A rule." in text and "+++ b/app/api/notes.py" in text
    assert eval_cases.checkers_for(cases["architecture-1"]) == ("architecture",)
    assert eval_cases.checkers_for(cases["clean-1"]) == eval_cases.DEFECT_KINDS
    assert "## Docs files" not in text


def test_the_docs_cases_hold_docs_and_the_docs_checker_gets_them():
    cases = {case.id: case for case in eval_cases.load_cases(FOLDER / "cases")}
    docs = [case for case in cases.values() if case.kind == "docs"]
    clean = [case for case in cases.values() if case.kind == "clean" and case.docs]
    assert len(docs) >= 3 and len(clean) >= 3
    for case in docs + clean:
        assert case.docs.startswith("### "), case.id
    text = eval_cases.case_input(cases["docs-1"], "1. A rule.")
    assert text.index("## Docs files") < text.index("## Change")
    assert "A title can be at most 80 characters." in text
    assert eval_cases.checkers_for(cases["docs-1"]) == ("docs",)
