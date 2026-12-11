"""Full local really local (issue #365, Task 7): T3 and T4 may name a local role, and the
fallback may be `none`. Stand-in runners only: no model is called."""
import re
import shutil
from pathlib import Path

import pytest

import events
import routing
from test_routing import (
    ROUTINE,
    SERVER,
    STAND_IN_ID,
    Gate,
    Labels,
    StandIn,
    Steps,
    line_number,
    logged,
    set_line,
    stand_ins,
    write_input,
)

ROOT = Path(__file__).resolve().parents[2]
NO_ANSWER = (False, routing.NO_ANSWER_FAILURE, 0)


def profile_project(tmp_path: Path, profile: str = "local") -> Path:
    """A project whose config.env holds a profile's lines, with a local model set up."""
    made = tmp_path / "project"
    (made / "factory").mkdir(parents=True)
    (made / ".factory").mkdir()
    shutil.copyfile(ROOT / "factory" / "routing.yaml", made / "factory" / "routing.yaml")
    shutil.copyfile(ROOT / "factory" / "profiles" / f"{profile}.env",
                    made / ".factory" / "config.env")
    (made / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")
    return made


@pytest.fixture
def local(tmp_path):
    return profile_project(tmp_path)


# --- the local profile sends nothing to a hosted model -----------------------------------------

def test_the_local_profile_routes_no_kind_to_a_hosted_model(local):
    table = routing.load(local / "factory" / "routing.yaml")
    settings = routing.read_settings(local)
    assert settings.open_weight and table.no_fallback(settings)
    for kind in table.kinds:
        for mark in ("routine", "judgment", None):
            level = table.levels[table.level_for(kind, mark, settings.open_weight)]
            model, cap = settings.target(level)
            assert settings.runner(level) != "frontier", (kind, mark)
            assert model not in routing.ALIASES and cap == 0, (kind, mark)
            assert model in (*routing.ROLES, routing.SCRIPT), (kind, mark)
    assert settings.names[table.fallback_model] == routing.NO_FALLBACK


@pytest.mark.parametrize("profile", ["frontier", "hybrid"])
def test_the_other_profiles_keep_hosted_t3_t4_and_a_fallback(tmp_path, profile):
    root = profile_project(tmp_path, profile)
    table = routing.load(root / "factory" / "routing.yaml")
    settings = routing.read_settings(root)
    assert [settings.runner(table.levels[name]) for name in ("T3", "T4")] == ["frontier"] * 2
    assert not table.no_fallback(settings)


def test_make_routes_shows_t3_t4_local_and_the_fallback_none(local, capsys):
    assert routing.main(["routes"], root=local, environ={}) == 0
    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split() for line in out.splitlines()
            if line and line.split()[0] in ("docs", "planning", "fallback")}
    assert rows["docs"][1:4] == ["T3", "coding", "local"]
    assert rows["planning"][1:4] == ["T4", "coding", "local"]
    assert rows["fallback"][1:5] == ["-", "none", "-", "-"]
    assert "$" not in out
    assert not any(alias in out for alias in routing.ALIASES)


# --- a local role on T3 or T4 -------------------------------------------------------------------

def test_a_local_role_on_t3_runs_on_the_local_runner_with_no_cap(tmp_path):
    root = profile_project(tmp_path, "frontier")
    set_line(root, "ROUTE_T3_MODEL", "coding")
    set_line(root, "ROUTE_T3_EFFORT", "off")
    local, frontier = StandIn(), StandIn()
    outcome = routing.run_job(routing.Job("docs", write_input(root), "routine", "7"), root,
                              {"RUN_MAX_USD": "0.01"}, stand_ins(local=local, frontier=frontier),
                              gh=ROUTINE, gate=Gate())
    assert outcome.ok and frontier.jobs == []
    [job] = local.jobs
    assert (job.level, job.model, job.cap_usd, job.effort) == ("T3", "coding", 0.0, "off")
    [decision] = logged(root)
    assert (decision["data"]["level"], decision["data"]["model"],
            decision["data"]["fallback"]) == ("T3", "coding", False)
    [usage] = logged(root, "model_usage")
    assert usage["data"]["model"] == "coding" and usage["data"]["cost_usd"] == 0
    assert all(events.problems(line) == [] for line in logged(root, None))


def test_a_local_role_on_t4_takes_a_judgment_job(local):
    local_runner, frontier = StandIn(), StandIn()
    routing.run_job(routing.Job("planning", write_input(local), None, "7"), local, {},
                    stand_ins(local=local_runner, frontier=frontier), gh=Labels(), gate=Gate())
    assert frontier.jobs == [] and [(job.level, job.model) for job in local_runner.jobs] == [
        ("T4", "coding")]


def test_make_job_says_a_local_t3_runs_on_the_local_model(local, capsys):
    code = routing.main(["job", "--kind", "docs", "--input", str(write_input(local)),
                         "--mark", "routine"], root=local, environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(), gh=ROUTINE, gate=Gate())
    out = capsys.readouterr().out
    assert code == 0
    assert "runs at T3 on the local model coding, effort off" in out
    assert "stopped above" not in out


def test_a_t2_job_that_fails_its_check_moves_up_to_a_local_t3_in_a_full_local_project(local):
    path = local / "factory" / "routing.yaml"
    path.write_text(path.read_text().replace("single-file-fix: T3", "single-file-fix: T2"))
    runner, frontier = Steps((True, "", 1), (True, "", 1), (True, "", 0)), StandIn()
    gate = Gate((2, "== test failed ==\nx"), (2, "== test failed ==\ny"))
    outcome = routing.run_job(routing.Job("single-file-fix", write_input(local), "routine", "7"),
                              local, {}, stand_ins(local=runner, frontier=frontier), gh=ROUTINE,
                              gate=gate)
    assert outcome.ok and frontier.jobs == []
    assert [(job.level, job.model) for job in runner.jobs] == [
        ("T2", "coding"), ("T2", "coding"), ("T3", "coding")]


# --- ROUTE_FALLBACK_MODEL=none ------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["commit-message", "docs"])
def test_with_no_fallback_a_local_model_that_does_not_answer_ends_the_job(tmp_path, kind):
    root = profile_project(tmp_path, "frontier")
    set_line(root, "ROUTE_FALLBACK_MODEL", "none")
    set_line(root, "ROUTE_T3_MODEL", "fast")
    runner, frontier, said = Steps(NO_ANSWER), StandIn(), []
    outcome = routing.run_job(routing.Job(kind, write_input(root), "routine", "7"), root, {},
                              stand_ins(local=runner, frontier=frontier), gh=ROUTINE,
                              gate=Gate(), say=said.append)
    assert not outcome.ok and frontier.jobs == [] and len(runner.jobs) == 1
    [line] = logged(root)
    assert line["data"]["fallback"] is False and line["data"]["result"] == "fail"
    assert said == [routing.NO_FALLBACK_RAN]


def test_with_no_fallback_and_no_local_model_the_job_runs_local_and_fails(tmp_path):
    root = profile_project(tmp_path, "frontier")
    set_line(root, "ROUTE_FALLBACK_MODEL", "none")
    (root / ".factory" / "local.env").unlink()
    runner = StandIn(ok=False, error=".factory/local.env is missing")
    frontier = StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=runner, frontier=frontier), gh=ROUTINE, gate=Gate())
    assert len(runner.jobs) == 1 and frontier.jobs == []


# --- a wrong value stops with one line ----------------------------------------------------------

@pytest.mark.parametrize(("name", "bad", "allowed"), [
    ("ROUTE_T3_MODEL", "gpt", "haiku, sonnet, opus, coding, fast"),
    ("ROUTE_T4_MODEL", STAND_IN_ID, "haiku, sonnet, opus, coding, fast"),
    ("ROUTE_FALLBACK_MODEL", "coding", "haiku, sonnet, opus, none"),
    ("ROUTE_T1_ROLE", "none", "coding, fast"),
])
def test_a_wrong_model_line_stops_with_one_line(local, capsys, name, bad, allowed):
    set_line(local, name, bad)
    assert routing.main(["routes"], root=local, environ={}) == 2
    err = capsys.readouterr().err.strip()
    assert len(err.splitlines()) == 1
    assert f".factory/config.env, line {line_number(local, name)}: {name}" in err
    assert allowed in err and not re.search(rf"\b{re.escape(bad)}\b", err.split(";")[0])


def test_the_effort_of_a_local_t3_takes_the_local_words(tmp_path):
    root = profile_project(tmp_path, "frontier")
    set_line(root, "ROUTE_T3_EFFORT", "off")
    with pytest.raises(routing.RoutingError) as caught:
        routing.read_settings(root)        # sonnet: off is no word of Claude Code
    assert "ROUTE_T3_EFFORT" in str(caught.value)
    assert "use one of: low," in str(caught.value)
    set_line(root, "ROUTE_T3_MODEL", "coding")
    assert routing.read_settings(root).efforts["ROUTE_T3_EFFORT"] == "off"
    set_line(root, "ROUTE_T3_EFFORT", "on")
    with pytest.raises(routing.RoutingError) as caught:
        routing.read_settings(root)
    assert "use one of: off, low" in str(caught.value)


# --- the scorecard check ------------------------------------------------------------------------

def _cell(missed=()):
    return {"thresholds": {"keeps_kind": not missed, "missed": list(missed)}}


def test_the_scorecard_judges_a_local_t3_as_a_local_level(local):
    table = routing.load(local / "factory" / "routing.yaml")
    settings = routing.read_settings(local)
    card = {"kinds": {"unit-test": {"models": {"coding@off": _cell(["success rate"])}},
                      "single-file-fix": {"models": {"coding@off": _cell()}}}}
    found = routing.check(table, card, settings)
    assert len(found) == 1 and found[0].startswith("unit-test at T3 uses coding@off")
    advice = routing.unjudged(table, card, settings)
    assert any(line.startswith("docs at T3 uses coding@off") for line in advice)
    assert not any(line.startswith("single-file-fix") for line in advice)


def test_a_local_t3_under_the_same_local_t4_is_not_told_to_move_up(local):
    # #371: full local T3 and T4 both run `coding`: moving up changes nothing
    table = routing.load(local / "factory" / "routing.yaml")
    settings = routing.read_settings(local)
    card = {"kinds": {"unit-test": {"models": {"coding@off": _cell(["success rate"])}}}}
    found = routing.check(table, card, settings)
    assert len(found) == 1 and "up one level" not in found[0]
    assert "T4 runs the same local role (coding)" in found[0]
    assert "ROUTE_T3_EFFORT" in found[0] and "LOCAL_CODING_MODEL in .factory/local.env" in found[0]


def test_a_local_t3_under_a_hosted_t4_is_still_told_to_move_up(tmp_path):
    made = profile_project(tmp_path, "hybrid")
    config = made / ".factory" / "config.env"
    config.write_text(re.sub(r"^ROUTE_T3_MODEL=.*$", "ROUTE_T3_MODEL=coding", config.read_text(),
                             flags=re.MULTILINE))
    table = routing.load(made / "factory" / "routing.yaml")
    settings = routing.read_settings(made)
    run = routing.pair(table.levels["T3"], settings)
    assert run.startswith("coding")
    card = {"kinds": {"unit-test": {"models": {run: _cell(["success rate"])}}}}
    found = routing.check(table, card, settings)
    assert len(found) == 1 and "Move it up one level in factory/routing.yaml" in found[0]
