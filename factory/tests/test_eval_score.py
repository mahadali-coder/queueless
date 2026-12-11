import eval_score


def row(checker, kind, verdict, findings=0, valid=True):
    return {"checker": checker, "kind": kind, "verdict": verdict, "findings": findings,
            "valid": valid}


def card(caught, false_alarms=0, invalid=0, name="tuning"):
    scores = {checker: {"defect_runs": 6, "caught": 6, "clean_runs": 12, "false_alarms": 0,
                        "invalid": 0} for checker in eval_score.PROMPTS}
    scores["spec"] = {"defect_runs": 6, "caught": caught, "clean_runs": 12,
                      "false_alarms": false_alarms, "invalid": invalid}
    return {"set": name, "repeats": 3, "runner": "test", "model": "none", "date": "2026-10-07",
            "prompts": {}, "scores": scores}


def test_caught_and_false_alarms_are_counted_per_checker():
    rows = [row("spec", "spec", "FAIL", 1), row("spec", "spec", "PASS"),
            row("spec", "clean", "PASS"), row("spec", "clean", "WARN", 2),
            row("test", "test", "WARN", 1)]
    scores = eval_score.score(rows)
    assert scores["spec"] == {"defect_runs": 2, "caught": 1, "clean_runs": 2, "false_alarms": 1,
                              "invalid": 0}
    assert scores["test"]["caught"] == 1
    assert scores["security"]["defect_runs"] == 0


def test_an_answer_that_is_not_valid_is_never_caught():
    scores = eval_score.score([row("spec", "spec", "WARN", 0, valid=False),
                               row("spec", "spec", "WARN", 0)])
    assert scores["spec"] == {"defect_runs": 2, "caught": 0, "clean_runs": 0, "false_alarms": 0,
                              "invalid": 1}


def test_a_warning_when_fewer_defects_are_caught():
    warnings = eval_score.compare(card(6), card(4))
    assert warnings == ["spec: defects caught fell from 6/6 to 4/6"]


def test_a_warning_when_false_alarms_or_invalid_answers_rise():
    warnings = eval_score.compare(card(6), card(6, false_alarms=3, invalid=2))
    assert warnings == ["spec: false alarms rose from 0/12 to 3/12",
                        "spec: invalid answers rose from 0/18 to 2/18"]


def test_no_warning_when_the_scores_are_the_same_or_better_or_of_another_set():
    assert eval_score.compare(card(4), card(6)) == []
    assert eval_score.compare(card(6), card(6)) == []
    assert eval_score.compare(card(6), card(0, name="heldout")) == []


def test_the_table_has_one_line_per_checker_and_says_what_it_is():
    text = eval_score.render(card(5, name="heldout") | {"scores": {
        checker: {"defect_runs": 3, "caught": 2, "clean_runs": 0, "false_alarms": 0, "invalid": 0}
        for checker in eval_score.PROMPTS}})
    lines = text.splitlines()
    assert "heldout set, 3 repeats" in lines[0]
    assert [line.split()[0] for line in lines[2:7]] == list(eval_score.PROMPTS)
    assert lines[2].split()[1:3] == ["2/3", "no-runs"]
    assert "not a measurement" in lines[-1]


def test_a_scorecard_from_before_the_docs_checker_still_renders():
    old = card(5) | {"scores": {name: card(5)["scores"][name] for name in eval_score.PROMPTS
                                if name != "docs"}}
    lines = eval_score.render(old).splitlines()
    assert [line.split()[0] for line in lines[2:6]] == [n for n in eval_score.PROMPTS
                                                        if n != "docs"]
    assert "not a measurement" in lines[-1]


def test_a_prompt_hash_changes_when_the_file_changes(tmp_path):
    for name in eval_score.PROMPTS:
        (tmp_path / f"{name}.md").write_text("one\n")
    before = eval_score.prompt_hashes(tmp_path)
    (tmp_path / "spec.md").write_text("two\n")
    after = eval_score.prompt_hashes(tmp_path)
    assert before["spec"] != after["spec"] and before["test"] == after["test"]
    assert set(before) == set(eval_score.PROMPTS)
