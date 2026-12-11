"""The routing file, `make job` and `make routes`. Stand-in runners only: no model is called."""
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

import events
import model_profiles
import routing
from gate_helpers import as_frontier
from make_helpers import makefile_text

ROOT = Path(__file__).resolve().parents[2]
PLANTED = "zebracorn" + "quill"                 # a word that is in no file of the starter
STAND_IN_ID = "vendor-" + "x9" + "/secret-model-" + "7b"   # looks like a private model ID
HOST = ".".join(["10", "1", "2", "3"])          # an address built from parts
SERVER = "http://" + HOST + ":9000/v1"

SPEC_TABLE = {
    "format": "T0", "lint-fix": "T0",
    "commit-message": "T1", "pr-summary": "T1",
    # unit-test and single-file-fix: T2 in the spec; moved to T3 by the first scorecard (P5-S9).
    # docs, log-sorting (T1) and first-review, test-check (T2): at T3 until a scorecard judges
    # them (spec 05, section 3, "Quality"; P5-S9a).
    "docs": "T3", "log-sorting": "T3",
    "unit-test": "T3", "single-file-fix": "T3", "first-review": "T3", "test-check": "T3",
    "small-feature": "T3", "multi-file-change": "T3",
    "spec-check": "T4", "security-check": "T4", "planning": "T4", "architecture": "T4",
}


@pytest.fixture
def root(tmp_path):
    """A project with the starter's routing file and settings file, and a local model set up
    (stand-in values: no runner in these tests reads them)."""
    made = tmp_path / "project"
    (made / "factory").mkdir(parents=True)
    (made / ".factory").mkdir()
    shutil.copyfile(ROOT / "factory" / "routing.yaml", made / "factory" / "routing.yaml")
    shutil.copyfile(ROOT / ".factory" / "config.env", made / ".factory" / "config.env")
    as_frontier(made)
    (made / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")
    return made


def set_line(root, name, value):
    path = root / ".factory" / "config.env"
    text = path.read_text(encoding="utf-8")
    assert re.search(rf"^{name}=", text, re.MULTILINE), name
    path.write_text(re.sub(rf"^{name}=.*$", f"{name}={value}", text, flags=re.MULTILINE),
                    encoding="utf-8")


def line_number(root, name):
    for number, text in enumerate(
            (root / ".factory" / "config.env").read_text(encoding="utf-8").splitlines(), 1):
        if text.startswith(f"{name}="):
            return number
    raise AssertionError(name)


class StandIn:
    """A runner that records what it was asked and answers as it is told."""

    def __init__(self, answered="", ok=True, text="", error=""):
        self.answered, self.ok, self.text, self.error = answered, ok, text, error
        self.jobs = []

    def __call__(self, job, root, environ):
        self.jobs.append(job)
        return routing.Outcome(ok=self.ok, error=self.error, answered=self.answered or job.model,
                               seconds=1.5, files_touched=0,
                               tokens={"input": 120, "output": 40}, text=self.text)


class Labels:
    """A stand-in for `gh`: the issue carries these labels. None: gh is not installed."""

    def __init__(self, *names, answer=None):
        self.answer = answer if answer is not None or names else (0, json.dumps({"labels": []}))
        if names:
            self.answer = (0, json.dumps({"labels": [{"name": name} for name in names]}))
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        return None if self.answer == "missing" else self.answer


ROUTINE = Labels("routine")


def stand_ins(**given):
    return {name: given.get(name, StandIn()) for name in ("script", "local", "frontier")}


def logged(root, kind="route_decision"):
    """The lines of one kind (None: every line). A local attempt also writes model_usage."""
    found, skipped = events.read_events(root / ".factory" / "log" / "events.jsonl")
    assert skipped == 0
    return [line for line in found if kind is None or line["event"] == kind]


def write_input(root, text="Write a commit message."):
    path = root / "input.txt"
    path.write_text(text, encoding="utf-8")
    return path


# --- the routing file ----------------------------------------------------------------------------

def test_the_routing_files_levels_and_kinds_are_all_known():
    made = routing.load(ROOT / "factory" / "routing.yaml")
    assert tuple(made.levels) == routing.LEVELS
    assert {made.levels[name].runner for name in made.levels} <= set(routing.RUNNERS)
    assert made.kinds == SPEC_TABLE
    assert set(made.checkers) == {"spec-check", "security-check"}
    assert made.checkers_floor == "T4"
    assert made.move_up == {"local_attempts": 2, "max_files": 3}
    assert made.levels["T2"].max_output_tokens and made.levels["T2"].max_output_tokens > 0


def test_routing_yaml_names_no_model():
    text = (ROOT / "factory" / "routing.yaml").read_text(encoding="utf-8")
    for alias in routing.ALIASES:
        assert alias not in text.lower(), alias
    data = yaml.safe_load(text)
    named = [data["fallback"]["model"], data["fallback"]["cap"],
             data["fallback"]["effort"]]
    for level in data["levels"].values():
        named += [level[key] for key in ("role", "model", "cap", "effort") if key in level]
    assert named and all(name in routing.SETTINGS for name in named), named
    assert not re.search(r":\s*(coding|fast)\s*$", text, re.MULTILINE)


@pytest.mark.parametrize("change", [
    ("T1: {runner: local", "T1: {runner: cloud"),
    ("commit-message: T1", "commit-message: T7"),
    ("role: ROUTE_T1_ROLE", "role: fast"),
    ("model: ROUTE_T3_MODEL", "model: sonnet"),
])
def test_a_routing_file_with_an_unknown_value_is_refused(tmp_path, change):
    text = (ROOT / "factory" / "routing.yaml").read_text(encoding="utf-8")
    assert change[0] in text, change[0]
    path = tmp_path / "routing.yaml"
    path.write_text(text.replace(change[0], change[1], 1), encoding="utf-8")
    with pytest.raises(routing.RoutingError):
        routing.load(path)


# --- the level of a job --------------------------------------------------------------------------

@pytest.mark.parametrize(("kind", "level"), sorted(SPEC_TABLE.items()))
def test_each_kind_marked_routine_lands_on_its_level(kind, level):
    made = routing.load(ROOT / "factory" / "routing.yaml")
    assert made.level_for(kind, "routine", open_weight=False) == level


@pytest.mark.parametrize("mark", [None, "", "judgment"])
def test_no_mark_or_judgment_runs_at_t4_and_says_why(mark):
    made = routing.load(ROOT / "factory" / "routing.yaml")
    chosen = made.route("commit-message", mark, open_weight=False)
    assert chosen.level == "T4" and chosen.mark == "judgment"
    if not mark:
        assert "no mark" in chosen.note and "judgment" in chosen.note


@pytest.mark.parametrize("kind", ["spec-check", "security-check"])
def test_a_checker_runs_at_t4_and_on_the_local_model_only_in_an_open_weight_project(kind):
    made = routing.load(ROOT / "factory" / "routing.yaml")
    assert made.level_for(kind, "routine", open_weight=False) == "T4"
    chosen = made.route(kind, "routine", open_weight=True)
    assert made.levels[chosen.level].runner == "local"
    assert "open-weight" in chosen.note and "local" in chosen.note
    assert made.route(kind, None, open_weight=True).level == chosen.level


def test_a_checker_kind_moved_below_t4_in_the_file_still_runs_at_t4(tmp_path):
    text = (ROOT / "factory" / "routing.yaml").read_text(encoding="utf-8")
    path = tmp_path / "routing.yaml"
    path.write_text(text.replace("spec-check: T4", "spec-check: T1"), encoding="utf-8")
    made = routing.load(path)
    chosen = made.route("spec-check", "routine", open_weight=False)
    assert chosen.level == "T4" and "never run below T4" in chosen.note


def test_an_unknown_kind_is_an_error_naming_the_known_kinds():
    made = routing.load(ROOT / "factory" / "routing.yaml")
    with pytest.raises(routing.RoutingError) as caught:
        made.route("poem", "routine", open_weight=False)
    message = str(caught.value)
    assert "poem" in message
    for kind in SPEC_TABLE:
        assert kind in message


def test_an_unknown_mark_is_an_error():
    made = routing.load(ROOT / "factory" / "routing.yaml")
    with pytest.raises(routing.RoutingError) as caught:
        made.route("docs", "quick", open_weight=False)
    assert "routine" in str(caught.value) and "judgment" in str(caught.value)


# --- the settings: every model choice is one line of .factory/config.env ----------------------

def test_the_settings_file_holds_every_model_choice_with_a_comment_above_each():
    lines = (ROOT / ".factory" / "config.env").read_text(encoding="utf-8").splitlines()
    expected = {"ROUTE_T1_ROLE": "fast", "ROUTE_T2_ROLE": "coding", "ROUTE_T3_MODEL": "sonnet",
                "ROUTE_T4_MODEL": "opus", "ROUTE_FALLBACK_MODEL": "haiku",
                "ROUTE_T3_CAP_USD": "0.50", "ROUTE_T4_CAP_USD": "2",
                "ROUTE_FALLBACK_CAP_USD": "0.50"}
    # The starter's values are the frontier profile's; a project holds the profile its set-up
    # applied (#380), so only the lines and their comments are checked in config.env.
    frontier = model_profiles.load("frontier", ROOT)
    for name, value in expected.items():
        assert frontier[name] == value, name
        [number] = [n for n, text in enumerate(lines) if text.startswith(f"{name}=")]
        assert lines[number - 1].startswith("# "), name
    assert set(expected) <= set(routing.SETTINGS)


def test_changing_one_setting_changes_the_route_with_no_code_change(root):
    frontier = StandIn()
    routing.run_job(routing.Job("small-feature", write_input(root), "routine", "7"), root, {},
                    stand_ins(frontier=frontier), gh=ROUTINE)
    set_line(root, "ROUTE_T3_MODEL", "haiku")
    set_line(root, "ROUTE_T3_CAP_USD", "0.25")
    routing.run_job(routing.Job("small-feature", write_input(root), "routine", "7"), root, {},
                    stand_ins(frontier=frontier), gh=ROUTINE)
    assert [(job.model, job.cap_usd) for job in frontier.jobs] == [("sonnet", 0.5),
                                                                  ("haiku", 0.25)]
    assert [line["data"]["model"] for line in logged(root)] == ["sonnet", "haiku"]


def test_moving_a_kind_in_the_routing_file_changes_its_level(root):
    path = root / "factory" / "routing.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "commit-message: T1", "commit-message: T3"), encoding="utf-8")
    frontier, local = StandIn(), StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(frontier=frontier, local=local), gh=ROUTINE)
    assert local.jobs == [] and [job.level for job in frontier.jobs] == ["T3"]


@pytest.mark.parametrize(("name", "bad", "allowed"), [
    ("ROUTE_T4_MODEL", STAND_IN_ID, "haiku, sonnet, opus"),
    ("ROUTE_FALLBACK_MODEL", "gpt", "haiku, sonnet, opus"),
    ("ROUTE_T1_ROLE", STAND_IN_ID, "coding, fast"),
    ("ROUTE_T3_CAP_USD", "lots", "a number of US dollars, 0.01 or more"),
    ("ROUTE_T4_CAP_USD", "-1", "a number of US dollars, 0.01 or more"),
    ("ROUTE_FALLBACK_CAP_USD", "0.001", "a number of US dollars, 0.01 or more"),
])
def test_an_unknown_model_name_names_the_line_to_fix(root, capsys, name, bad, allowed):
    set_line(root, name, bad)
    code = routing.main(["job", "--kind", "docs", "--input", str(write_input(root)),
                         "--mark", "routine"], root=root, environ={}, runners=stand_ins(),
                        gh=ROUTINE)
    err = capsys.readouterr().err.strip()
    assert code == 2
    assert len(err.splitlines()) == 1
    assert f".factory/config.env, line {line_number(root, name)}: {name}" in err
    assert allowed in err
    assert bad not in err
    assert not (root / ".factory" / "log").exists()


def test_a_missing_setting_names_the_line_to_add(root, capsys):
    path = root / ".factory" / "config.env"
    path.write_text(re.sub(r"^ROUTE_T2_ROLE=.*\n", "", path.read_text(encoding="utf-8"),
                           flags=re.MULTILINE), encoding="utf-8")
    assert routing.main(["routes"], root=root, environ={}) == 2
    err = capsys.readouterr().err
    assert "ROUTE_T2_ROLE" in err and "coding, fast" in err


def test_make_routes_prints_every_kind_with_its_model(root, capsys):
    set_line(root, "ROUTE_T4_MODEL", "sonnet")
    assert routing.main(["routes"], root=root, environ={}) == 0
    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split() for line in out.splitlines() if line.strip()}
    for kind, level in SPEC_TABLE.items():
        assert rows[kind][1] == level, kind
    assert rows["commit-message"][2] == "fast" and rows["first-review"][2] == "sonnet"
    assert rows["small-feature"][2] == "sonnet" and "$0.50" in rows["small-feature"]
    assert rows["planning"][2] == "sonnet" and "$2.00" in rows["planning"]
    assert rows["format"][2] == "script"
    assert rows["fallback"][2] == "haiku" and "$0.50" in rows["fallback"]
    assert "judgment" in out and "T4" in out


def test_make_routes_says_when_checkers_run_local_in_an_open_weight_project(root, capsys):
    set_line(root, "ROUTE_OPEN_WEIGHT", "yes")
    assert routing.main(["routes"], root=root, environ={}) == 0
    out = capsys.readouterr().out
    row = next(line for line in out.splitlines() if line.startswith("spec-check "))
    assert "coding" in row and "open-weight" in row


# --- one job ------------------------------------------------------------------------------------

def test_a_routine_job_runs_on_the_runner_of_its_level_with_the_role(root):
    local = StandIn()
    outcome = routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"),
                              root, {}, stand_ins(local=local), gh=ROUTINE)
    assert outcome.ok and outcome.answered == "fast"
    [job] = local.jobs
    assert (job.level, job.model) == ("T1", "fast")
    assert job.effort == "off"


def test_a_frontier_job_carries_the_cap(root):
    frontier = StandIn()
    routing.run_job(routing.Job("planning", write_input(root), "judgment", "7"), root, {},
                    stand_ins(frontier=frontier), gh=ROUTINE)
    [job] = frontier.jobs
    assert (job.level, job.model, job.cap_usd) == ("T4", "opus", 2.0)


def test_the_event_is_good_and_holds_no_text_and_no_private_id(root):
    local = StandIn(answered=STAND_IN_ID, text=f"the answer {PLANTED}", ok=False,
                    error=f"failed near {PLANTED} on {STAND_IN_ID}")
    routing.run_job(routing.Job("commit-message", write_input(root, f"a prompt {PLANTED}"),
                                "routine", "7"), root, {"FACTORY_RUN_ID": "r1"},
                    stand_ins(local=local), gh=ROUTINE)
    raw = (root / ".factory" / "log" / "events.jsonl").read_text(encoding="utf-8")
    assert PLANTED not in raw and STAND_IN_ID not in raw and "secret-model" not in raw
    [line] = logged(root)
    assert line["event"] == "route_decision"
    assert events.problems(line) == []
    assert line["task_id"] == "7" and line["run_id"] == "r1"
    assert line["data"]["level"] == "T1" and line["data"]["kind"] == "commit-message"
    assert line["data"]["model"] == "another model"
    assert line["data"]["fallback"] is False
    assert line["data"]["result"] == "fail" and line["data"]["attempt"] == 1
    assert line["data"]["input_tokens"] == 120 and line["data"]["output_tokens"] == 40


def test_the_event_names_the_role_or_alias_that_answered(root):
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root,
                    {}, stand_ins(), gh=ROUTINE)
    routing.run_job(routing.Job("planning", write_input(root), None, "7"), root, {}, stand_ins(),
                    gh=Labels())
    found = logged(root)
    assert [(line["data"]["level"], line["data"]["model"], line["data"]["mark"])
            for line in found] == [("T1", "fast", "routine"), ("T4", "opus", "judgment")]
    assert all(events.problems(line) == [] for line in found)


def test_the_route_decision_keys_are_registered_with_types():
    assert dict(events.KINDS["route_decision"]) == {
        "kind": "label", "mark": "label", "level": "label", "model": "label",
        "fallback": "flag", "attempt": "number", "result": "label", "seconds": "number",
        "input_tokens": "number", "output_tokens": "number", "effort": "label"}


def test_a_failure_of_no_known_kind_is_one_attempt(root):
    """Only a clear failure moves a job; a failure the runner does not name stays one attempt."""
    local, frontier = StandIn(ok=False, error="refused"), StandIn()
    outcome = routing.run_job(routing.Job("pr-summary", write_input(root), "routine", "7"),
                              root, {}, stand_ins(local=local, frontier=frontier), gh=ROUTINE)
    assert not outcome.ok
    assert len(local.jobs) == 1 and frontier.jobs == []
    assert [line["data"]["fallback"] for line in logged(root)] == [False]


# --- the fallback and the move up (P5-S5) -------------------------------------------------------

class Steps:
    """A runner that answers with the next outcome of a list: (ok, failure, files) each."""

    def __init__(self, *steps, text=""):
        self.steps, self.text, self.jobs = list(steps), text, []

    def __call__(self, job, root, environ):
        self.jobs.append(job)
        ok, failure, files = self.steps.pop(0)
        return routing.Outcome(ok=ok, error="" if ok else f"failed: {failure}",
                               answered="" if failure == routing.NO_ANSWER_FAILURE else job.model,
                               seconds=2.0, files_touched=files,
                               tokens={"input": 10, "output": 5}, text=self.text,
                               failure=failure)


class Gate:
    """A stand-in for the router's gate: the next (code, output) of a list."""

    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def __call__(self, root, environ):
        self.seen.append(dict(environ))
        return self.answers.pop(0)


NO_ANSWER = (False, "no-answer", 0)
ANSWERED = (True, "", 1)        # the session ended and changed one file


def job_of(root, kind="single-file-fix", text="Fix the price rounding."):
    return routing.Job(kind, write_input(root, text), "routine", "7")


@pytest.fixture
def t2_fix(root):
    """single-file-fix at T2, as the throwaway change of the real run sets it."""
    path = root / "factory" / "routing.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("single-file-fix: T3",
                                                             "single-file-fix: T2"),
                    encoding="utf-8")
    return root


def test_a_local_model_that_does_not_answer_falls_back_once_to_the_small_frontier_model(t2_fix):
    local, frontier = Steps(NO_ANSWER), Steps((True, "", 0))
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=Gate())
    assert outcome.ok and outcome.fallback
    [job] = frontier.jobs
    assert (job.model, job.cap_usd) == ("haiku", 0.5)
    found = logged(t2_fix)
    assert [(line["data"]["level"], line["data"]["model"], line["data"]["fallback"],
             line["data"]["attempt"], line["data"]["result"]) for line in found] == [
        ("T2", "no answer", False, 1, "fail"), ("T2", "haiku", True, 2, "pass")]
    assert all(events.problems(line) == [] for line in found)


def test_the_fallback_runs_only_once_and_a_failed_fallback_ends_the_job(t2_fix):
    local, frontier = Steps(NO_ANSWER), Steps((False, "no-answer", 0))
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=Gate())
    assert not outcome.ok
    assert len(local.jobs) == 1 and len(frontier.jobs) == 1


def test_the_person_sees_that_the_small_frontier_model_answered(t2_fix, capsys):
    local, frontier = Steps(NO_ANSWER), Steps((True, "", 0), text="done\n")
    code = routing.main(["job", "--kind", "single-file-fix", "--input",
                         str(write_input(t2_fix)), "--mark", "routine"], root=t2_fix,
                        environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local, frontier=frontier), gh=ROUTINE,
                        gate=Gate())
    out = capsys.readouterr().out
    assert code == 0
    assert "the local model did not answer; the small frontier model did" in out


def test_the_person_sees_why_the_local_model_did_not_answer_with_no_private_name(t2_fix,
                                                                                  capsys):
    (t2_fix / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")

    def local(job, root, environ):
        return routing.Outcome(False, f"{STAND_IN_ID} at {SERVER}: connection refused", "",
                               1.0, 0, failure=routing.NO_ANSWER_FAILURE)

    frontier = Steps((False, "", 0))
    code = routing.main(["job", "--kind", "single-file-fix", "--input",
                         str(write_input(t2_fix)), "--mark", "routine"], root=t2_fix,
                        environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local, frontier=frontier), gh=ROUTINE,
                        gate=Gate())
    shown = capsys.readouterr()
    assert code == 1
    assert "connection refused" in shown.out
    assert STAND_IN_ID not in shown.out + shown.err and HOST not in shown.out + shown.err
    assert "failed at T2 (haiku)" in shown.err


def test_the_routers_gate_decides_a_local_job_that_changed_files(t2_fix):
    gate = Gate((0, ""))
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {"FACTORY_RUN_ID": "r1"},
                              stand_ins(local=Steps(ANSWERED)), gh=ROUTINE, gate=gate)
    assert outcome.ok
    [seen] = gate.seen
    assert seen["FACTORY_TASK_ID"] == "7" and seen["FACTORY_RUN_ID"] == "r1"
    assert [line["data"]["result"] for line in logged(t2_fix)] == ["pass"]


def test_a_local_job_that_changed_nothing_has_nothing_to_check(t2_fix):
    gate = Gate()
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {},
                              stand_ins(local=Steps((True, "", 0))), gh=ROUTINE, gate=gate)
    assert outcome.ok and gate.seen == []


def test_a_t2_job_whose_check_still_fails_after_two_local_attempts_moves_to_t3(t2_fix):
    long_output = "== test failed ==\n" + "E   assert 1 == 2\n" * 2000
    local = Steps(ANSWERED, ANSWERED, text=f"the local answer {PLANTED}")
    frontier = Steps((True, "", 1))
    gate = Gate((2, "== test failed ==\nfirst"), (2, long_output))
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=gate)
    assert outcome.ok and not outcome.fallback and outcome.level == "T3"
    assert [job.level for job in local.jobs] == ["T2", "T2"]
    [job] = frontier.jobs
    assert (job.level, job.model, job.cap_usd) == ("T3", "sonnet", 0.5)
    prompt = routing.job_prompt(job)
    assert prompt.startswith("Fix the price rounding.")
    assert long_output[:routing.FAILURE_LIMIT] in prompt
    assert long_output[:routing.FAILURE_LIMIT + 1] not in prompt     # cut to the set length
    assert PLANTED not in prompt                                     # only the output
    assert [(line["data"]["level"], line["data"]["result"], line["data"]["attempt"])
            for line in logged(t2_fix)] == [("T2", "fail", 1), ("T2", "fail", 2),
                                            ("T3", "pass", 3)]


def test_the_second_local_attempt_gets_the_first_failure_output(t2_fix):
    local = Steps(ANSWERED, ANSWERED)
    routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local),
                    gh=ROUTINE, gate=Gate((2, "== test failed ==\nfirst"), (0, "")))
    assert routing.job_prompt(local.jobs[0]) == "Fix the price rounding."
    assert "first" in routing.job_prompt(local.jobs[1])


def test_more_than_three_files_touched_moves_to_t3_at_once(t2_fix):
    local, frontier, gate = Steps((True, "", 4)), Steps((True, "", 0)), Gate()
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=gate)
    assert outcome.ok and len(local.jobs) == 1 and gate.seen == []
    [job] = frontier.jobs
    assert job.level == "T3" and "4 files" in routing.job_prompt(job)


def test_lint_still_failing_moves_to_t3_at_once(t2_fix):
    local, frontier = Steps(ANSWERED), Steps((True, "", 0))
    routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local, frontier=frontier),
                    gh=ROUTINE, gate=Gate((2, "== lint failed ==\nE501 line too long")))
    assert len(local.jobs) == 1
    [job] = frontier.jobs
    assert job.level == "T3" and "E501" in routing.job_prompt(job)


def test_t3_failing_never_goes_back_down(t2_fix):
    local = Steps(ANSWERED, ANSWERED)
    frontier = Steps((False, "check", 1))
    gate = Gate((2, "== test failed ==\nx"), (2, "== test failed ==\ny"))
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=gate)
    assert not outcome.ok and outcome.level == "T3"
    assert len(local.jobs) == 2 and len(frontier.jobs) == 1


def test_a_job_that_starts_at_t3_and_fails_is_one_attempt(root):
    local, frontier = Steps(), Steps((False, "no-answer", 0))
    outcome = routing.run_job(job_of(root), root, {}, stand_ins(local=local, frontier=frontier),
                              gh=ROUTINE, gate=Gate())
    assert not outcome.ok and local.jobs == [] and len(frontier.jobs) == 1


def test_a_t1_job_moves_up_one_level_to_t2(root):
    local = Steps((True, "", 5), (True, "", 0))
    routing.run_job(job_of(root, "commit-message"), root, {}, stand_ins(local=local),
                    gh=ROUTINE, gate=Gate())
    assert [(job.level, job.model) for job in local.jobs] == [("T1", "fast"), ("T2", "coding")]


def test_an_open_weight_project_never_goes_to_a_frontier_model(t2_fix):
    set_line(t2_fix, "ROUTE_OPEN_WEIGHT", "yes")
    local, frontier = Steps(NO_ANSWER), Steps()
    outcome = routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                                    frontier=frontier),
                              gh=ROUTINE, gate=Gate())
    assert not outcome.ok and frontier.jobs == []
    local = Steps((True, "", 9))
    routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local, frontier=frontier),
                    gh=ROUTINE, gate=Gate())
    assert frontier.jobs == []


def local_project(root):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")
    (root / ".qwen").mkdir()
    (root / ".qwen" / "settings.json").write_text("{}", encoding="utf-8")


def t2_job(root):
    return routing.Job("unit-test", write_input(root), "routine", "7", level="T2",
                       model="coding")


def refused(argv, **kwargs):
    """As Qwen Code answered in the P5-S5 run where nothing listened: the model is named, with
    0 tokens, and the result is an error."""
    return Done(1, json.dumps([{"type": "assistant", "message": {"id": "m1", "model": STAND_IN_ID,
                                                                 "content": []}},
                               {"type": "result", "is_error": True,
                                "result": "Connection error: connection refused",
                                "usage": {"input_tokens": 0, "output_tokens": 0}}]))


def timed_out(argv, **kwargs):
    raise routing.subprocess.TimeoutExpired(argv, 5)


def not_its_format(argv, **kwargs):
    return Done(0, "Plain words, not JSON")


@pytest.mark.parametrize("run", [refused, timed_out, not_its_format])
def test_run_local_names_a_model_that_did_not_answer(root, run):
    local_project(root)
    outcome = routing.run_local(t2_job(root), root, {}, run=run)
    assert not outcome.ok and outcome.failure == routing.NO_ANSWER_FAILURE


def test_a_local_model_that_failed_with_no_output_names_no_model(root):
    """Spec 05, section 2, rule 5: the event names the model that really answered."""
    local_project(root)
    outcome = routing.run_local(t2_job(root), root, {}, run=refused)
    assert outcome.failure == routing.NO_ANSWER_FAILURE and outcome.answered == ""


def test_a_local_model_that_wrote_output_then_failed_is_still_named(root):
    local_project(root)

    def worked_then_failed(argv, **kwargs):
        return Done(1, json.dumps([
            {"type": "assistant", "message": {"id": "m1", "model": STAND_IN_ID, "content": []}},
            {"type": "result", "is_error": True, "result": "Tool error",
             "usage": {"input_tokens": 50, "output_tokens": 30}}]))

    outcome = routing.run_local(t2_job(root), root, {}, run=worked_then_failed)
    assert outcome.failure == routing.NO_ANSWER_FAILURE and outcome.answered == "coding"


def test_the_event_of_a_local_model_that_did_not_answer_says_no_answer(t2_fix):
    local_project(t2_fix)
    local = lambda job, root, environ: routing.run_local(job, root, environ, run=refused)  # noqa: E731
    routing.run_job(job_of(t2_fix), t2_fix, {}, stand_ins(local=local,
                                                          frontier=Steps((True, "", 0))),
                    gh=ROUTINE, gate=Gate())
    first = logged(t2_fix)[0]["data"]
    assert (first["model"], first["output_tokens"], first["fallback"]) == ("no answer", 0, False)


def test_run_local_with_no_local_settings_does_not_fall_back(root):
    (root / ".factory" / "local.env").unlink()
    outcome = routing.run_local(t2_job(root), root, {}, run=refused)
    assert not outcome.ok and outcome.failure != routing.NO_ANSWER_FAILURE


def test_run_local_tells_the_stop_hook_that_the_router_checks(root):
    local_project(root)
    seen = []
    routing.run_local(t2_job(root), root, {"PATH": "/bin"},
                      run=lambda argv, **kwargs: seen.append(kwargs["env"]) or Done(0, "[]"))
    assert seen[0]["FACTORY_JOB_CHECKS"] == "router"


def test_run_frontier_does_not_tell_the_stop_hook_to_skip(root):
    seen = []
    job = routing.Job("small-feature", write_input(root), "routine", "7", level="T3",
                      model="sonnet", cap_usd=0.5)
    routing.run_frontier(job, root, {"PATH": "/bin", "FACTORY_JOB_CHECKS": "router"},
                         run=lambda argv, **kwargs: seen.append(kwargs["env"])
                         or Done(0, json.dumps({"result": "ok"})))
    assert "FACTORY_JOB_CHECKS" not in seen[0]


def test_the_failed_steps_of_the_gate_output():
    assert routing.failed_steps("pass   lint (3 ms)\n== lint failed ==\nx\n== test failed ==\n"
                                ) == {"lint", "test"}
    assert routing.failed_steps("all fine") == set()


def test_a_file_already_changed_before_the_job_counts_when_the_job_changes_it(repo):
    (repo / "a.txt").write_text("changed before\n")
    before = routing._changed(repo)
    (repo / "a.txt").write_text("changed by the job\n")
    (repo / "b.txt").write_text("new\n")
    assert routing._touched(before, routing._changed(repo)) == 2
    assert routing._touched(before, before) == 0


def test_routes_no_longer_says_the_fallback_is_not_active(root, capsys):
    assert routing.main(["routes"], root=root, environ={}) == 0
    assert "not active" not in capsys.readouterr().out


# --- make job --------------------------------------------------------------------------------

def test_make_job_prints_the_level_the_model_the_time_and_where_the_answer_is(root, capsys):
    local = StandIn(text=f"Fix the parser {PLANTED}\n")
    code = routing.main(["job", "--kind", "commit-message", "--input", str(write_input(root)),
                         "--mark", "routine"], root=root, environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local), gh=ROUTINE)
    out = capsys.readouterr().out
    assert code == 0
    assert "T1" in out and "fast" in out and "1.5 seconds" in out
    [path] = re.findall(r"\.factory/jobs/[A-Za-z0-9_.-]+\.txt", out)
    assert (root / path).read_text(encoding="utf-8") == f"Fix the parser {PLANTED}\n"
    assert PLANTED not in out


def test_make_job_with_no_mark_says_it_counts_as_judgment(root, capsys):
    frontier = StandIn()
    code = routing.main(["job", "--kind", "docs", "--input", str(write_input(root))],
                        root=root, environ={}, runners=stand_ins(frontier=frontier),
                        gh=Labels())
    out = capsys.readouterr().out
    assert code == 0 and "judgment" in out and "T4" in out and "opus" in out
    assert [job.cap_usd for job in frontier.jobs] == [2.0]


def test_make_job_reads_the_open_weight_setting(root, capsys):
    set_line(root, "ROUTE_OPEN_WEIGHT", "yes")
    local = StandIn()
    assert routing.main(["job", "--kind", "security-check", "--input",
                         str(write_input(root))], root=root, environ={},
                        runners=stand_ins(local=local), gh=Labels()) == 0
    assert [job.model for job in local.jobs] == ["coding"]
    assert "open-weight" in capsys.readouterr().out


def test_make_job_with_an_unknown_kind_names_the_known_kinds(root, capsys):
    code = routing.main(["job", "--kind", "poem", "--input", str(write_input(root))],
                        root=root, environ={}, runners=stand_ins(), gh=Labels())
    err = capsys.readouterr().err
    assert code == 2 and "commit-message" in err and "single-file-fix" in err
    assert not (root / ".factory" / "log").exists()


def test_make_job_with_a_missing_input_says_so(root, capsys):
    code = routing.main(["job", "--kind", "docs", "--input", str(root / "none.txt")],
                        root=root, environ={}, runners=stand_ins(), gh=ROUTINE)
    assert code == 2 and "input" in capsys.readouterr().err.lower()


def test_a_failed_job_ends_with_1_and_shows_no_private_name(root, capsys):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")
    local = StandIn(ok=False, error=f"{STAND_IN_ID} at {SERVER} failed")
    code = routing.main(["job", "--kind", "commit-message", "--input", str(write_input(root)),
                         "--mark", "routine"], root=root, environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local), gh=ROUTINE)
    shown = capsys.readouterr()
    assert code == 1
    assert STAND_IN_ID not in shown.out + shown.err and HOST not in shown.out + shown.err
    assert "fast" in shown.out + shown.err


# --- the real runners, with a stand-in for the program they start ------------------------------

class Done:
    def __init__(self, code, out, err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def test_run_frontier_passes_the_alias_and_the_spending_cap(root):
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        return Done(0, json.dumps({"result": "done", "modelUsage": {"claude-x-sonnet-9": {}},
                                   "usage": {"input_tokens": 5, "output_tokens": 2}}))

    job = routing.Job("small-feature", write_input(root), "routine", "7", level="T3",
                      model="sonnet", cap_usd=0.5)
    outcome = routing.run_frontier(job, root, {"PATH": "/bin"}, run=run)
    [(argv, kwargs)] = seen
    assert argv[:2] == ["claude", "-p"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--max-budget-usd") + 1] == "0.50"
    assert argv[argv.index("--output-format") + 1] == "json"
    assert kwargs["cwd"] == root
    assert outcome.ok and outcome.answered == "sonnet" and outcome.text == "done"
    assert outcome.tokens == {"input": 5, "output": 2}


@pytest.mark.parametrize("cap", [0.0, 0.001])
def test_run_frontier_refuses_a_job_with_no_cap(root, cap):
    job = routing.Job("planning", write_input(root), "judgment", "7", level="T4", model="opus",
                      cap_usd=cap)
    with pytest.raises(routing.RoutingError):
        routing.run_frontier(job, root, {}, run=lambda *a, **k: Done(0, "{}"))


def test_run_local_uses_the_roles_model_and_a_throwaway_home(root):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=" + STAND_IN_ID
        + "\nLOCAL_FAST_MODEL=small-one\n", encoding="utf-8")
    (root / ".qwen").mkdir()
    (root / ".qwen" / "settings.json").write_text("{}", encoding="utf-8")
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        output = [{"type": "assistant", "message": {"id": "m1", "model": STAND_IN_ID,
                                                    "content": []}},
                  {"type": "result", "result": "the answer", "is_error": False,
                   "usage": {"input_tokens": 9, "output_tokens": 3}}]
        return Done(0, json.dumps(output))

    job = routing.Job("unit-test", write_input(root), "routine", "7", level="T2",
                      model="coding")
    outcome = routing.run_local(job, root, {"HOME": "/home/someone", "OPENAI_API_KEY": "k",
                                            "PATH": "/bin", "FACTORY_TASK_ID": "7"}, run=run)
    [(argv, kwargs)] = seen
    assert argv[0] == "qwen" and argv[argv.index("-m") + 1] == STAND_IN_ID
    assert kwargs["env"]["HOME"] != "/home/someone" and "OPENAI_API_KEY" not in kwargs["env"]
    assert kwargs["env"]["FACTORY_TASK_ID"] == "7"
    assert kwargs["cwd"] == root
    assert outcome.ok and outcome.answered == "coding" and outcome.text == "the answer"
    assert outcome.tokens == {"input": 9, "output": 3}


def test_run_local_without_the_tools_files_says_what_to_run(root):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=" + SERVER + "\nLOCAL_CODING_MODEL=a\n"
        "LOCAL_FAST_MODEL=b\n", encoding="utf-8")
    job = routing.Job("unit-test", write_input(root), "routine", "7", level="T2",
                      model="coding")
    outcome = routing.run_local(job, root, {}, run=lambda *a, **k: Done(0, "[]"))
    assert not outcome.ok and "make ai-tools-local" in outcome.error


def test_run_script_runs_the_kinds_command_on_the_input(root):
    seen = []
    job = routing.Job("format", write_input(root), "routine", "7", level="T0", model="script")
    outcome = routing.run_script(job, root, {}, run=lambda argv, **k: seen.append(argv)
                                 or Done(0, "1 file reformatted"))
    [argv] = seen
    assert argv[-1] == str(job.input_path) and "ruff" in argv
    assert outcome.ok and outcome.answered == "script"


# --- the files around it ------------------------------------------------------------------------

def test_the_answers_folder_is_ignored_by_git():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".factory/jobs/" in lines


def test_the_makefile_has_job_and_routes():
    text = makefile_text()
    phony = next(line for line in text.splitlines() if line.startswith(".PHONY:")).split()
    assert "job" in phony and "routes" in phony
    for name in ("KIND", "INPUT", "MARK"):
        assert f'"$${name}"' in text.split("\njob:\n", 1)[1].split("\n\n", 1)[0]


def test_the_guide_shows_how_to_change_which_model_does_what():
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    part = guide.split("## Which model does which job", 1)[1].split("\n## ", 1)[0]
    assert "### Change which model does what" in part
    for words in ("ROUTE_T3_MODEL=", "ROUTE_T4_CAP_USD=", "commit-message: T", "make routes",
                  "make job KIND=", "judgment", "routine", "ROUTE_OPEN_WEIGHT"):
        assert words in part, words


# --- review fixes: the mark is the issue's label, set by a person -------------------------------

def job_args(root, kind="commit-message", mark=None):
    words = ["job", "--kind", kind, "--input", str(write_input(root))]
    return words + (["--mark", mark] if mark else [])


def test_routine_on_the_command_line_is_not_proof_without_the_label(root, capsys):
    local, frontier, gh = StandIn(), StandIn(), Labels("risk-low")
    code = routing.main(job_args(root, mark="routine"), root=root,
                        environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local, frontier=frontier), gh=gh)
    out = capsys.readouterr().out
    assert code == 0 and local.jobs == [] and [job.level for job in frontier.jobs] == ["T4"]
    assert gh.calls == [["issue", "view", "7", "--json", "labels"]]
    assert "the issue is not labelled routine by a person" in out


def test_the_routine_label_on_the_issue_makes_the_job_routine_with_no_mark(root, capsys):
    local = StandIn()
    code = routing.main(job_args(root), root=root, environ={"FACTORY_TASK_ID": "#7"},
                        runners=stand_ins(local=local), gh=Labels("routine", "risk-low"))
    assert code == 0 and [job.level for job in local.jobs] == ["T1"]
    assert "(routine)" in capsys.readouterr().out


def test_judgment_on_the_command_line_is_always_taken_and_asks_no_one(root):
    gh, frontier = Labels("routine"), StandIn()
    assert routing.main(job_args(root, mark="judgment"), root=root,
                        environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(frontier=frontier), gh=gh) == 0
    assert gh.calls == [] and [job.level for job in frontier.jobs] == ["T4"]


@pytest.mark.parametrize(("task", "gh"), [
    ("feature-login", Labels("routine")),               # no issue number
    ("", Labels("routine")),                            # no task at all
    ("7", Labels(answer="missing")),                    # gh is not installed
    ("7", Labels(answer=(1, "not signed in"))),         # gh fails
    ("7", Labels(answer=(0, "not json"))),              # gh answers something else
])
def test_with_no_readable_routine_label_the_job_runs_as_judgment_and_says_why(root, capsys,
                                                                               task, gh):
    local, frontier = StandIn(), StandIn()
    environ = {"FACTORY_TASK_ID": task} if task else {}
    code = routing.main(job_args(root, mark="routine"), root=root, environ=environ,
                        runners=stand_ins(local=local, frontier=frontier), gh=gh)
    out = capsys.readouterr().out
    assert code == 0 and local.jobs == [] and len(frontier.jobs) == 1
    [why] = [line for line in out.splitlines() if "not labelled routine" in line]
    assert "judgment" in why


def test_run_job_reads_the_label_itself(root):
    local, frontier = StandIn(), StandIn()
    routing.run_job(routing.Job("unit-test", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=Labels())
    assert local.jobs == [] and [job.level for job in frontier.jobs] == ["T4"]
    assert [line["data"]["mark"] for line in logged(root)] == ["judgment"]


@pytest.mark.parametrize("mark", [None, "judgment"])
def test_a_program_kind_stays_t0_whatever_the_mark(root, capsys, mark):
    script, frontier = StandIn(), StandIn()
    code = routing.main(job_args(root, kind="format", mark=mark), root=root, environ={},
                        runners=stand_ins(script=script, frontier=frontier), gh=Labels())
    out = capsys.readouterr().out
    assert code == 0 and frontier.jobs == [] and [job.level for job in script.jobs] == ["T0"]
    assert "program" in out and "no model" in out


def test_routes_never_prints_a_cap_of_zero(root, capsys):
    set_line(root, "ROUTE_T3_CAP_USD", "0.01")
    assert routing.main(["routes"], root=root, environ={}) == 0
    out = capsys.readouterr().out
    assert "$0.00" not in out and "$0.01" in out


def test_an_input_that_is_not_utf8_text_is_one_line_with_no_traceback(root, capsys):
    path = root / "input.bin"
    path.write_bytes(b"\xff\xfe\x00bad")
    code = routing.main(["job", "--kind", "docs", "--input", str(path)], root=root,
                        environ={}, runners=stand_ins(), gh=Labels())
    err = capsys.readouterr().err
    assert code == 2 and len(err.strip().splitlines()) == 1
    assert "UTF-8" in err and "Traceback" not in err


def test_an_input_above_the_limit_is_refused(root, capsys):
    path = root / "big.txt"
    path.write_text("a" * (routing.INPUT_LIMIT + 1), encoding="utf-8")
    code = routing.main(["job", "--kind", "docs", "--input", str(path)], root=root,
                        environ={}, runners=stand_ins(), gh=Labels())
    err = capsys.readouterr().err
    assert code == 2 and len(err.strip().splitlines()) == 1 and "100 KB" in err
    assert routing.INPUT_LIMIT == 100 * 1024


def test_a_runner_given_an_unreadable_input_fails_with_a_reason(root):
    path = root / "input.bin"
    path.write_bytes(b"\xff\xfe")
    job = routing.Job("small-feature", path, "routine", "7", level="T3", model="sonnet",
                      cap_usd=0.5)
    outcome = routing.run_frontier(job, root, {}, run=lambda *a, **k: Done(0, "{}"))
    assert not outcome.ok and "UTF-8" in outcome.error


def test_the_guide_says_what_the_mark_rule_enforces_and_what_is_not_counted():
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    part = guide.split("## Which model does which job", 1)[1].split("\n## ", 1)[0]
    for words in ("gh issue view", "not labelled routine by a person", "`MARK=judgment`",
                  "stays at T0", "actor", "files_touched", "100 KB"):
        assert words in part, words


# --- review fix 2: the task of the label check is bound to the branch ---------------------------

def on_branch(root, branch):
    from gate_helpers import git
    git(root.parent, "init", "-q", "-b", branch, root.name)
    git(root, "config", "user.email", "dev@example.org")
    git(root, "config", "user.name", "Dev")
    git(root, "commit", "-q", "--allow-empty", "-m", "Start")


def test_an_environment_task_that_differs_from_the_branch_runs_as_judgment(root, capsys):
    on_branch(root, "7")
    gh, local, frontier = Labels("routine"), StandIn(), StandIn()
    code = routing.main(job_args(root), root=root, environ={"FACTORY_TASK_ID": "9"},
                        runners=stand_ins(local=local, frontier=frontier), gh=gh)
    out = capsys.readouterr().out
    assert code == 0 and local.jobs == [] and [job.level for job in frontier.jobs] == ["T4"]
    assert gh.calls == []
    [why] = [line for line in out.splitlines() if "does not match the branch" in line]
    assert "judgment" in why


def test_run_job_binds_the_given_task_to_the_branch(root):
    on_branch(root, "7")
    local, frontier = StandIn(), StandIn()
    routing.run_job(routing.Job("unit-test", write_input(root), "routine", "9"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=Labels("routine"))
    assert local.jobs == [] and [job.level for job in frontier.jobs] == ["T4"]


@pytest.mark.parametrize("given", [None, "7", "#7"])
def test_the_branch_task_is_used_and_a_matching_environment_is_fine(root, given):
    on_branch(root, "7")
    gh, local = Labels("routine"), StandIn()
    environ = {"FACTORY_TASK_ID": given} if given else {}
    assert routing.main(job_args(root), root=root, environ=environ,
                        runners=stand_ins(local=local), gh=gh) == 0
    assert [job.level for job in local.jobs] == ["T1"]
    assert gh.calls == [["issue", "view", "7", "--json", "labels"]]


def test_with_no_task_on_the_branch_the_environment_task_is_used(root):
    on_branch(root, "main")
    gh, local = Labels("routine"), StandIn()
    assert routing.main(job_args(root), root=root, environ={"FACTORY_TASK_ID": "9"},
                        runners=stand_ins(local=local), gh=gh) == 0
    assert gh.calls == [["issue", "view", "9", "--json", "labels"]]
    assert [job.level for job in local.jobs] == ["T1"]


def test_the_guide_says_when_the_environment_task_is_trusted_and_who_may_label():
    guide = (ROOT / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    part = guide.split("## Which model does which job", 1)[1].split("\n## ", 1)[0]
    for words in ("does not match the branch", "is then trusted", "set by a person",
                  "can label issues", "rule R3"):
        assert words in part, words


# --- review fix 3: a branch `<issue number>-<short name>` names its issue -----------------------

def test_a_branch_named_number_dash_name_reads_that_issue(root):
    on_branch(root, "42-login")
    gh, local = Labels("routine"), StandIn()
    assert routing.main(job_args(root), root=root, environ={}, runners=stand_ins(local=local),
                        gh=gh) == 0
    assert gh.calls == [["issue", "view", "42", "--json", "labels"]]
    assert [job.level for job in local.jobs] == ["T1"]


@pytest.mark.parametrize("given", ["42", "#42", "42-login"])
def test_an_environment_task_with_the_branchs_number_matches(root, given):
    on_branch(root, "42-login")
    gh, local = Labels("routine"), StandIn()
    assert routing.main(job_args(root), root=root, environ={"FACTORY_TASK_ID": given},
                        runners=stand_ins(local=local), gh=gh) == 0
    assert gh.calls == [["issue", "view", "42", "--json", "labels"]]
    assert [job.level for job in local.jobs] == ["T1"]


def test_an_environment_task_with_another_number_runs_as_judgment(root, capsys):
    on_branch(root, "42-login")
    gh, local, frontier = Labels("routine"), StandIn(), StandIn()
    assert routing.main(job_args(root), root=root, environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(local=local, frontier=frontier), gh=gh) == 0
    assert gh.calls == [] and local.jobs == [] and len(frontier.jobs) == 1
    assert "does not match the branch" in capsys.readouterr().out


@pytest.mark.parametrize(("task", "number"), [
    ("42", "42"), ("#42", "42"), ("42-login", "42"), ("42-", "42"), ("login-42", None),
    ("1234567890-x", None), ("feature-login", None), ("", None), (None, None)])
def test_the_issue_number_of_a_task(task, number):
    assert routing.issue_number(task) == number


# --- found by the real run (P5-S5) --------------------------------------------------------------

def test_run_local_reads_an_answer_longer_than_a_pipe_holds(root):
    """Qwen Code ends before a pipe takes more than 64 KB of its answer, so the answer is cut
    and no longer reads as JSON. The answer goes to a file instead."""
    local_project(root)
    long_text = "x" * 200_000
    answer = json.dumps([{"type": "assistant", "message": {"id": "m1", "model": STAND_IN_ID,
                                                           "content": []}},
                         {"type": "result", "result": long_text, "is_error": False}])

    def run(argv, **kwargs):
        assert "capture_output" not in kwargs
        kwargs["stdout"].write(answer)
        return Done(0, None)

    outcome = routing.run_local(t2_job(root), root, {}, run=run)
    assert outcome.ok and outcome.text == long_text


def test_the_routers_gate_does_not_get_the_variables_of_make_job(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(routing.hook_core, "run_gate",
                        lambda root, environ: seen.append(dict(environ)) or (0, ""))
    routing.router_gate(tmp_path, {"KIND": "docs", "INPUT": "a.txt", "MARK": "routine",
                                   "MAKEFLAGS": "s", "MAKELEVEL": "1", "MFLAGS": "-s",
                                   "PATH": "/bin", "FACTORY_TASK_ID": "7"})
    assert seen == [{"PATH": "/bin", "FACTORY_TASK_ID": "7"}]


# --- final-review fixes (P5-S9a) ----------------------------------------------------------------

@pytest.mark.parametrize(("run_max", "sent"), [("0.20", "0.20"), ("5", "0.50")])
def test_run_frontier_spends_no_more_than_run_max_usd(root, run_max, sent):
    """Plan 4b's rule: the lower of RUN_MAX_USD and the script's own cap, never higher."""
    set_line(root, "RUN_MAX_USD", run_max)
    seen = []
    job = routing.Job("small-feature", write_input(root), "routine", "7", level="T3",
                      model="sonnet", cap_usd=0.5)
    routing.run_frontier(job, root, {}, run=lambda argv, **kwargs: seen.append(argv)
                         or Done(0, json.dumps({"result": "ok"})))
    assert seen[0][seen[0].index("--max-budget-usd") + 1] == sent


def test_make_job_on_a_frontier_level_says_and_uses_the_lower_run_max_usd(root, capsys):
    set_line(root, "RUN_MAX_USD", "0.20")
    frontier = StandIn()
    code = routing.main(["job", "--kind", "planning", "--input", str(write_input(root))],
                        root=root, environ={}, runners=stand_ins(frontier=frontier),
                        gh=Labels())
    assert code == 0 and "$0.20" in capsys.readouterr().out
    assert [job.cap_usd for job in frontier.jobs] == [0.2]


def test_the_run_max_usd_of_the_environment_counts_too(root):
    frontier = StandIn()
    routing.run_job(routing.Job("planning", write_input(root), "judgment", "7"), root,
                    {"RUN_MAX_USD": "0.30"}, stand_ins(frontier=frontier), gh=ROUTINE)
    assert [job.cap_usd for job in frontier.jobs] == [0.3]


def test_with_no_local_model_set_up_a_routine_local_job_runs_on_the_fallback(root):
    """Spec 05, "What a team must bring": a team without local models leaves them empty, and
    every job then goes to frontier models."""
    (root / ".factory" / "local.env").unlink()
    local, frontier, said = StandIn(), StandIn(), []
    outcome = routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"),
                              root, {}, stand_ins(local=local, frontier=frontier), gh=ROUTINE,
                              say=said.append)
    assert outcome.ok and outcome.fallback and local.jobs == []
    [job] = frontier.jobs
    assert (job.model, job.cap_usd) == ("haiku", 0.5)
    assert len(said) == 1 and "no local model is set up" in said[0]
    [line] = logged(root)
    assert (line["data"]["level"], line["data"]["model"], line["data"]["fallback"]) == (
        "T1", "haiku", True)
    assert events.problems(line) == []


def test_a_local_file_left_empty_counts_as_no_local_model(root):
    (root / ".factory" / "local.env").write_text(
        "LOCAL_BASE_URL=\nLOCAL_CODING_MODEL=\nLOCAL_FAST_MODEL=\n", encoding="utf-8")
    local, frontier = StandIn(), StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=ROUTINE)
    assert local.jobs == [] and [job.model for job in frontier.jobs] == ["haiku"]


def test_a_local_file_half_filled_is_a_setting_to_fix_not_a_fallback(root):
    (root / ".factory" / "local.env").write_text("LOCAL_BASE_URL=" + SERVER + "\n",
                                                 encoding="utf-8")
    local, frontier = StandIn(ok=False, error="LOCAL_CODING_MODEL is missing"), StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=ROUTINE)
    assert len(local.jobs) == 1 and frontier.jobs == []


def test_an_open_weight_project_with_no_local_model_never_goes_to_the_frontier(root):
    set_line(root, "ROUTE_OPEN_WEIGHT", "yes")
    (root / ".factory" / "local.env").unlink()
    local, frontier = StandIn(ok=False, error="local.env is missing"), StandIn()
    routing.run_job(routing.Job("commit-message", write_input(root), "routine", "7"), root, {},
                    stand_ins(local=local, frontier=frontier), gh=ROUTINE)
    assert len(local.jobs) == 1 and frontier.jobs == []


def test_make_job_with_no_local_model_tells_the_person_why_the_frontier_answered(root, capsys):
    (root / ".factory" / "local.env").unlink()
    code = routing.main(["job", "--kind", "commit-message", "--input", str(write_input(root)),
                         "--mark", "routine"], root=root, environ={"FACTORY_TASK_ID": "7"},
                        runners=stand_ins(), gh=ROUTINE)
    out = capsys.readouterr().out
    assert code == 0
    assert "no local model is set up" in out and "haiku" in out
    assert "the local model did not answer" not in out
