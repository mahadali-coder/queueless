"""routing.check: the routing file must follow the model scorecard. No model is called."""
import json
import re
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

import eval_models
import routing
from gate_helpers import as_frontier, run, settings

ROOT = Path(__file__).resolve().parents[2]
REPORT = ".factory/reports/models-scorecard.json"
PLANTED_ID = "vendor-" + "x9" + "/secret-model-" + "7b"


def cell(missed=()):
    return {"thresholds": {"keeps_kind": not missed, "missed": list(missed)}}


def card(**cells):
    """A scorecard of the shape eval_models writes: kind -> role -> cell."""
    kinds = {"commit-message": {"fast": cell(), "coding": cell(["median time"])},
             "pr-summary": {"fast": cell(), "coding": cell(["median time"])},
             "unit-test": {"fast": cell(), "coding": cell(["median time"])},
             "single-file-fix": {"fast": cell(), "coding": cell(["median time"])},
             "small-feature": {"fast": cell(["success rate"]), "coding": cell(["success rate"])}}
    for kind, models in cells.items():
        kinds[kind] = models
    return {"kinds": {kind: {"models": models} for kind, models in kinds.items()}}


@pytest.fixture
def table():
    return routing.load(ROOT / "factory" / "routing.yaml")


def test_the_routing_file_agrees_with_the_first_scorecard(table):
    assert routing.check(table, card()) == []


def test_a_kind_kept_local_that_missed_a_threshold_fails_naming_both(table):
    bad = card(**{"commit-message": {"fast": cell(["median time"])}})
    found = routing.check(table, bad)
    assert len(found) == 1
    assert "commit-message" in found[0] and "median time" in found[0]
    assert "T1" in found[0] and "fast" in found[0]


def test_every_missed_threshold_is_named(table):
    bad = card(**{"pr-summary": {"fast": cell(["success rate", "median time"])}})
    found = routing.check(table, bad)
    assert "success rate" in found[0] and "median time" in found[0]


def test_the_role_comes_from_the_settings_when_given(table):
    bad = card(**{"commit-message": {"fast": cell(), "coding": cell(["median time"])}})
    found = routing.check(table, bad, {"ROUTE_T1_ROLE": "coding", "ROUTE_T2_ROLE": "coding"})
    mine = [line for line in found if line.startswith("commit-message")]
    assert len(mine) == 1 and "coding" in mine[0] and "median time" in mine[0]


def test_a_kind_at_a_frontier_level_is_not_judged_by_role_cells(table):
    """With the role lines alone no alias is known: frontier kinds are judged only by the cell
    of their own pair (see test_check_judges_a_frontier_pair)."""
    bad = card(**{"small-feature": {"fast": cell(["median time"]), "coding": cell(["median time"])},
                  "unit-test": {"fast": cell(["median time"]), "coding": cell(["median time"])}})
    assert table.kinds["small-feature"] == "T3" and table.kinds["unit-test"] == "T3"
    assert routing.check(table, bad) == []


def test_unit_test_and_single_file_fix_follow_the_scorecard(table):
    assert table.kinds["unit-test"] == "T3" and table.kinds["single-file-fix"] == "T3"
    assert table.kinds["commit-message"] == "T1" and table.kinds["pr-summary"] == "T1"


def test_no_scorecard_is_not_a_failure(table):
    assert routing.check(table, {}) == []
    assert routing.check(table, None) == []
    assert "scorecard" in routing.NO_SCORECARD and "make eval-models" in routing.NO_SCORECARD
    # Issue #258: a newcomer must not think the paid run is a step of the set-up.
    assert "optional" in routing.NO_SCORECARD and "paid model calls" in routing.NO_SCORECARD


def test_kinds_with_no_row_are_not_judged_and_are_listed(table):
    moved = replace(table, kinds={**table.kinds, "docs": "T1", "test-check": "T2"})
    assert routing.unjudged(moved, card()) == [
        "docs at T1 uses fast; the scorecard did not measure it",
        "test-check at T2 uses coding; the scorecard did not measure it"]


def test_the_shipped_table_keeps_local_only_kinds_the_scorecard_judges(table):
    """Spec 05, section 3, "Quality": a kind with no verdict is not kept local (P5-S9a)."""
    assert routing.unjudged(table, card()) == []
    for kind in ("docs", "log-sorting", "first-review", "test-check"):
        assert table.kinds[kind] == "T3", kind


def test_a_cell_without_a_verdict_is_not_judged(table):
    partial = card(**{"commit-message": {"fast": {"runs": 0}}})
    assert routing.check(table, partial) == []


def test_a_cell_with_no_baseline_verdict_is_advice_not_a_failure(table):
    none = {"keeps_kind": None, "missed": [], "note": "no runs of the baseline model"}
    local_only = card(**{"commit-message": {"fast": {"thresholds": none}},
                         "pr-summary": {"fast": {"thresholds": none}}})
    assert routing.check(table, local_only) == []
    assert any(line.startswith("commit-message ") for line in routing.unjudged(table, local_only))


def real_rows(models, passed_fast=True):
    rows = []
    for kind in ("commit-message", "pr-summary"):
        for model in models:
            for repeat in range(3):
                ok = passed_fast or model != "fast"
                seconds = 5.0 if model == "sonnet" else 6.0
                rows.append(eval_models.Row(model, f"{kind}-1", kind, False, repeat, ok,
                                            seconds, 0, 0, model))
    return rows


def test_it_reads_what_eval_models_really_writes(table):
    agree = eval_models.scorecard(real_rows(["fast", "coding", "sonnet"]))
    assert routing.check(table, agree) == []
    assert routing.unjudged(table, agree) == []                       # it was judged
    bad = eval_models.scorecard(real_rows(["fast", "coding", "sonnet"], passed_fast=False))
    found = routing.check(table, bad)
    assert len(found) == 2 and "success rate" in found[0]
    local_only = eval_models.scorecard(real_rows(["fast", "coding"]))
    assert routing.check(table, local_only) == []
    assert any(line.startswith("commit-message ") for line in routing.unjudged(table, local_only))


def test_the_messages_hold_no_model_id(table):
    bad = card(**{"commit-message": {"fast": cell(["median time"])}})
    assert PLANTED_ID not in "".join(routing.check(table, bad))


# --- make check -----------------------------------------------------------------------------------

@pytest.fixture
def project(repo):
    (repo / "factory").mkdir()
    (repo / ".factory").mkdir()
    shutil.copyfile(ROOT / "factory" / "routing.yaml", repo / "factory" / "routing.yaml")
    shutil.copyfile(ROOT / ".factory" / "config.env", repo / ".factory" / "config.env")
    as_frontier(repo)
    return repo


def put_card(project, data):
    path = project / REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_without_a_scorecard_the_step_is_not_run_and_the_gate_passes(capsys, project, tmp_path):
    # Unknown is not zero: nothing was compared, so the step never says pass (plan 7a, P7-S1b).
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 0
    assert "not run  routing (" in out
    assert "pass     routing (" not in out
    assert routing.NO_SCORECARD in err


def test_without_a_scorecard_the_line_says_it_is_optional(capsys, project, tmp_path):
    # Issue #323: on every new project, so it must not look like a fault.
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    line = next(line for line in out.splitlines() if " routing (" in line)
    assert line.startswith("not run  routing (optional: no model scorecard yet, see make "
                           "eval-models) ("), line
    assert "warning" not in err


def test_a_step_not_run_is_logged_as_not_run(capsys, project, tmp_path):
    run(capsys, project, settings(tmp_path), "--full")
    lines = [json.loads(line) for line in
             (project / ".factory/log/events.jsonl").read_text(encoding="utf-8").splitlines()]
    steps = {line["data"]["step"]: line["data"]["result"] for line in lines
             if line.get("event") == "check_step"}
    assert steps["routing"] == "not_run"


def test_an_unreadable_scorecard_is_not_run_too(capsys, project, tmp_path):
    path = project / REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 0 and "not run  routing (" in out
    assert "scorecard cannot be read" in err and "make eval-models" in err
    assert "optional" in err and "paid model calls" in err


def test_check_passes_when_the_file_agrees(capsys, project, tmp_path):
    put_card(project, card())
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 0 and "pass     routing (" in out
    assert "median time" not in err


def test_check_fails_when_the_file_disagrees(capsys, project, tmp_path):
    # The shipped T1 runs `fast` with thinking off: its cell is `fast@off`.
    put_card(project, card(**{"pr-summary": {"fast@off": cell(["median time"])}}))
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 2
    assert "fail     routing (" in out
    assert "pr-summary" in err and "median time" in err


def test_check_reads_the_role_from_the_settings_file(capsys, project, tmp_path):
    lines = (project / ".factory" / "config.env").read_text().replace(
        "ROUTE_T1_ROLE=fast", "ROUTE_T1_ROLE=coding")
    (project / ".factory" / "config.env").write_text(lines)
    put_card(project, card(**{"commit-message": {"fast@off": cell(),
                                                 "coding@off": cell(["median time"])}}))
    code, _, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 2 and "commit-message" in err and "coding@off" in err


def test_check_without_a_routing_file_adds_no_step(capsys, repo, tmp_path):
    code, out, err = run(capsys, repo, settings(tmp_path), "--full")
    assert code == 0 and "routing" not in out and err == ""


def test_check_with_a_broken_routing_file_still_fails(capsys, project, tmp_path):
    (project / "factory" / "routing.yaml").write_text("levels: 3\n", encoding="utf-8")
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 2 and "fail     routing (" in out and "routing.yaml" in err


# --- the pair each level uses (P5-S13) ---------------------------------------------------------

NAMES = {"ROUTE_T1_ROLE": "fast", "ROUTE_T2_ROLE": "coding", "ROUTE_T3_MODEL": "sonnet",
         "ROUTE_T4_MODEL": "opus", "ROUTE_FALLBACK_MODEL": "haiku"}


def using(**efforts):
    return routing.Settings(dict(NAMES), {}, False, {f"ROUTE_{k}_EFFORT": v
                                                     for k, v in efforts.items()})


def test_pair_names_the_model_and_the_effort_of_a_level(table):
    found = using(T1="off", T2="", T3="medium")
    assert routing.pair(table.levels["T1"], found) == "fast@off"
    assert routing.pair(table.levels["T2"], found) == "coding"
    assert routing.pair(table.levels["T3"], found) == "sonnet@medium"
    assert routing.pair(table.levels["T4"], found) == "opus"


def test_check_judges_a_frontier_pair(table):
    assert table.kinds["unit-test"] == "T3"
    scored = card(**{"unit-test": {"sonnet@low": cell(["success rate"]),
                                   "sonnet": {"thresholds": {"baseline": True}}}})
    found = routing.check(table, scored, using(T3="low"))
    assert len(found) == 1
    assert "unit-test" in found[0] and "T3" in found[0] and "sonnet@low" in found[0]
    assert "success rate" in found[0]
    # The default effort is judged by the plain cell: the baseline keeps its kind.
    assert routing.check(table, scored, using(T3="")) == []


def test_an_old_scorecard_still_reads(table):
    """Review Focus 3: cells named without an effort are the tool's default effort."""
    old = card(**{kind: {"fast": cell(), "sonnet": {"thresholds": {"baseline": True}}}
                  for kind in ("commit-message", "pr-summary")})
    old["kinds"]["commit-message"]["models"]["fast"] = cell(["median time"])
    set_off = using(T1="off")
    assert routing.check(table, old, set_off) == []
    advice = routing.unjudged(table, old, set_off)
    assert ("commit-message at T1 uses fast@off; the scorecard did not measure it"
            in advice)
    assert any("pr-summary" in line and "fast@off" in line for line in advice)
    found = routing.check(table, old, using(T1=""))
    assert len(found) == 1 and "commit-message" in found[0] and "fast" in found[0]


def test_a_measured_frontier_kind_with_no_cell_for_its_pair_is_advice(table):
    scored = card()
    scored["kinds"]["unit-test"]["models"]["sonnet"] = {"thresholds": {"baseline": True}}
    advice = routing.unjudged(table, scored, using(T3="high"))
    assert "unit-test at T3 uses sonnet@high; the scorecard did not measure it" in advice
    assert not any(line.startswith("docs") for line in advice)    # not measured: silent


def test_check_in_make_check_judges_the_pair_of_the_settings_file(capsys, project, tmp_path):
    config = project / ".factory" / "config.env"
    config.write_text(re.sub(r"^ROUTE_T3_EFFORT=.*$", "ROUTE_T3_EFFORT=low", config.read_text(),
                             flags=re.MULTILINE))
    scored = card(**{"unit-test": {"sonnet@low": cell(["median time"])}})
    put_card(project, scored)
    code, out, err = run(capsys, project, settings(tmp_path), "--full")
    assert code == 2 and "fail     routing (" in out
    assert "unit-test" in err and "sonnet@low" in err


def test_a_kind_at_the_top_level_is_not_told_to_move_up(table):
    top = replace(table, kinds={**table.kinds, "unit-test": "T4"})
    scored = card(**{"unit-test": {"opus": cell(["median time"])}})
    found = routing.check(top, scored, using())
    assert len(found) == 1 and "unit-test at T4 uses opus" in found[0]
    assert "up one level" not in found[0] and "ROUTE_T4_EFFORT" in found[0]
