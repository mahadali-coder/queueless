import json
import re
from pathlib import Path

import yaml

import eval_score
import pr_notices
from gate_helpers import git
from make_helpers import makefile_text
from spec_format import POINTS_HEADING

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
SPEC = ("# Login\n\n## Acceptance points\n\n- [ ] A user can log in.\n"
        "- [ ] A wrong password is refused.\n\n## Notes\n\n- [ ] not a point\n")


def start(repo, spec=SPEC):
    (repo / "docs" / "specs").mkdir(parents=True)
    (repo / "docs" / "specs" / "login.md").write_text(spec)
    (repo / "app.py").write_text("x = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Spec and code", "-m", "Step: P1-S1")
    git(repo, "checkout", "-q", "-b", "feature")


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Change", "-m", "Step: P1-S1")


def test_points_and_code_changed_together_get_no_notice(repo):
    # Issue #347: a spec changes with its code in one pull request; that is the normal case.
    start(repo)
    (repo / "docs" / "specs" / "login.md").write_text(SPEC.replace("is refused", "is allowed"))
    (repo / "app.py").write_text("x = 2\n")
    commit(repo)
    assert not hasattr(pr_notices, "acceptance_notice")
    assert pr_notices.collect(repo, "main") == []


def test_the_script_exits_0_even_when_git_cannot_find_the_base(repo, capsys):
    assert pr_notices.main(["--root", str(repo), "--base", "origin/nowhere"]) == 0
    assert "::notice" in capsys.readouterr().out


def test_the_notice_workflow_is_advice_only():
    text = (WORKFLOWS / "pr-notices.yml").read_text()
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read"}
    assert "factory-check" not in text
    for action in re.findall(r"uses:\s*(\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action
    run = next(step["run"] for step in workflow["jobs"]["notices"]["steps"] if "run" in step)
    assert "|| true" in run
    assert "../gate/factory/scripts/pr_notices.py" in run


def test_the_required_workflow_never_runs_a_checker_or_an_eval():
    # Rule R2: no AI verdict and no eval score can fail the required check.
    text = (WORKFLOWS / "factory-check.yml").read_text()
    for word in ("eval-checkers", "eval_checkers", "validate", "pr_notices", "evalframework"):
        assert word not in text, word
    recipe = re.search(r"^check:\n((?:\t.*\n)+)", makefile_text(), re.MULTILINE)
    assert recipe and recipe.group(1) == "\t@factory/scripts/check.sh --full\n"


def test_the_guides_and_the_issue_template_use_the_same_heading():
    assert POINTS_HEADING in (ROOT / ".github" / "ISSUE_TEMPLATE" / "task.md").read_text()
    assert POINTS_HEADING in (ROOT / "docs" / "specs" / "README.md").read_text()
    rules = (ROOT / "docs" / "guides" / "architecture-rules.md").read_text()
    numbered = [line for line in rules.splitlines() if re.match(r"^\d+\. ", line)]
    assert len(numbered) >= 3
    assert "true or false" in rules


def prompts_and_cards(repo, caught):
    folder = repo / "factory" / "validators"
    folder.mkdir(parents=True)
    for name in eval_score.PROMPTS:
        (folder / f"{name}.md").write_text("the first wording\n")
    cards = repo / "factory" / "evals" / "checkers"
    cards.mkdir(parents=True)
    entry = {"defect_runs": 6, "caught": 6, "clean_runs": 12, "false_alarms": 0, "invalid": 0}
    scores = {name: dict(entry) for name in eval_score.PROMPTS}
    base = {"set": "tuning", "prompts": eval_score.prompt_hashes(folder), "scores": scores}
    (cards / "baseline.json").write_text(json.dumps(base))
    scores = {name: dict(entry, caught=caught) for name in eval_score.PROMPTS}
    (cards / "scorecard.json").write_text(json.dumps(dict(base, scores=scores)))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Prompts and scorecards", "-m", "Step: P1-S1")
    git(repo, "checkout", "-q", "-b", "feature")


def test_a_changed_prompt_without_a_new_scorecard_gets_a_notice(repo):
    prompts_and_cards(repo, caught=6)
    (repo / "factory" / "validators" / "spec.md").write_text("a new wording\n")
    commit(repo)
    notes = pr_notices.scorecard_notice(repo, "main")
    assert [(level, title) for level, title, _ in notes] == [("notice", "A checker prompt changed")]
    assert "make eval-checkers" in notes[0][2]


def test_a_score_below_the_baseline_gets_a_warning_and_exit_0(repo, capsys):
    prompts_and_cards(repo, caught=3)
    (repo / "a.txt").write_text("changed\n")
    commit(repo)
    notes = pr_notices.scorecard_notice(repo, "main")
    assert len(notes) == 5 and notes[0][0] == "warning"
    assert "spec: defects caught fell from 6/6 to 3/6" in notes[0][2]
    assert pr_notices.main(["--root", str(repo), "--base", "main"]) == 0
    assert "::warning title=A checker score is lower" in capsys.readouterr().out
