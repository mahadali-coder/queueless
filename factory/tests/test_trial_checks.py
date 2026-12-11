"""The three new checks of `make trial`, and how the gateway's log is read. No network, no
Docker: the gateway's log and the results are stand-ins. The model names are made up."""
import json

import trial_checks
from trial_checks import HELPER_ID, PROTOCOL, Limits, TaskResult, checks, read_calls

CODER = "maker-a/coder-7b"          # made-up model IDs, never a real one
QUICK = "maker-b/quick-2b"
EXPECTED = {"local-coding": CODER, "local-fast": QUICK}
LIMITS = Limits(seconds=600)


def task(ident="t1", ended=True, passed=True, note="", models=(), seconds=10.0, calls=(),
         started=1000.0):
    return TaskResult(ident, ended, passed, note, list(models), seconds, list(calls), started)


def five(**changes):
    return [task(f"t{number}", **changes) for number in range(1, 6)]


def call(asked="local-coding", deployment=f"hosted_vllm/{CODER}", answered=CODER, at=1001.0,
         completion=20, cap=4000, thinking=None, **more):
    found = {"asked": asked, "deployment": deployment, "answered": answered, "at": at,
             "completion_tokens": completion, "max_tokens": cap, "thinking": thinking}
    found.update(more)
    return found


def by_name(found):
    return {what: (result, detail) for what, result, detail in found}


def line(**fields):
    return f"{trial_checks.MARK} {json.dumps(fields)}"


# --- how the gateway's log is read ---------------------------------------------------------

def test_the_log_lines_of_one_call_are_joined_and_other_lines_are_skipped():
    text = "\n".join([
        "INFO:     127.0.0.1:5000 - \"POST /v1/messages HTTP/1.1\" 200 OK",
        line(id="a", asked="local-coding", at=5.0),
        "not json " + trial_checks.MARK + " {broken",
        line(id="a", group="local-coding", deployment=f"hosted_vllm/{CODER}", answered=CODER,
             completion_tokens=30, reasoning_tokens=26, max_tokens=300, at=6.0),
        line(id="b", asked="local-helper", at=7.0),
        line(id="b", error="ProxyModelNotFoundError", at=7.1),
    ])
    calls = read_calls(text)
    assert [c["asked"] for c in calls] == ["local-coding", "local-helper"]
    first = calls[0]
    assert first["deployment"] == f"hosted_vllm/{CODER}" and first["at"] == 5.0
    assert first["thinking"] is True and first["max_tokens"] == 300
    assert calls[1]["error"] == "ProxyModelNotFoundError" and "deployment" not in calls[1]


def test_a_call_without_its_first_line_takes_the_group_as_the_name_asked():
    calls = read_calls(line(id="c", group="local-fast", deployment=f"x/{QUICK}",
                            reasoning_tokens=0))
    assert calls[0]["asked"] == "local-fast" and calls[0]["thinking"] is False


# --- multi-step tool use -------------------------------------------------------------------

def test_all_five_finished_passes_multi_step_tool_use_even_if_one_was_not_solved():
    results = five()
    results[2] = task("t3", passed=False)
    found = by_name(checks(results, [call()], EXPECTED, LIMITS))
    assert found["multi-step tool use"][0] == "pass"


def test_a_protocol_error_fails_multi_step_tool_use():
    results = five()
    results[1] = task("t2", passed=False, note=f"{PROTOCOL}: the model answered in prose")
    result, detail = by_name(checks(results, [call()], EXPECTED, LIMITS))["multi-step tool use"]
    assert result == "fail" and "t2" in detail


def test_a_task_that_did_not_finish_fails_multi_step_tool_use_with_its_reason():
    results = five()
    results[4] = task("t5", ended=False, passed=False, note="stopped after 600 seconds")
    result, detail = by_name(checks(results, [call()], EXPECTED, LIMITS))["multi-step tool use"]
    assert result == "fail" and "t5" in detail and "stopped after 600 seconds" in detail


def test_the_helper_run_is_not_one_of_the_tasks():
    results = [*five(), task(HELPER_ID, passed=False, note=f"{PROTOCOL}: x")]
    assert by_name(checks(results, [call()], EXPECTED, LIMITS))["multi-step tool use"][0] == \
        "pass"


# --- model identity ------------------------------------------------------------------------

def test_identity_passes_when_every_call_was_answered_by_the_model_asked():
    log = [call(), call(asked="local-fast", deployment=f"hosted_vllm/{QUICK}", answered=QUICK),
           # The gateway names the public name as the answering model on one path: the
           # deployment it called still proves the model.
           call(answered="local-coding")]
    result, detail = by_name(checks(five(), log, EXPECTED, LIMITS))["model identity"]
    assert result == "pass" and "3 calls" in detail


def test_a_fallback_in_the_gateway_fails_identity():
    log = [call(), call(deployment=f"hosted_vllm/{QUICK}", answered=QUICK)]
    result, detail = by_name(checks(five(), log, EXPECTED, LIMITS))["model identity"]
    assert result == "fail" and "1 of 2" in detail


def test_a_model_name_rewritten_on_the_way_fails_identity():
    log = [call(answered="maker-c/other-1b")]
    assert by_name(checks(five(), log, EXPECTED, LIMITS))["model identity"][0] == "fail"


def test_a_call_for_a_name_the_trial_does_not_know_fails_identity():
    log = [call(), call(asked="claude-sonnet-x")]
    result, detail = by_name(checks(five(), log, EXPECTED, LIMITS))["model identity"]
    assert result == "fail" and "does not know" in detail


def test_a_call_that_failed_at_the_gateway_is_not_an_answer():
    log = [call(), {"asked": "local-helper", "error": "ProxyModelNotFoundError", "at": 1.0}]
    assert by_name(checks(five(), log, EXPECTED, LIMITS))["model identity"][0] == "pass"


def test_without_the_gateway_identity_is_read_from_the_answers_of_the_tool():
    expected = {CODER: CODER, QUICK: QUICK}
    good = five(calls=[{"answered": CODER, "thinking": True}])
    assert by_name(checks(good, None, expected, LIMITS))["model identity"][0] == "pass"
    bad = five(calls=[{"answered": CODER}])
    bad[3] = task("t4", calls=[{"answered": "maker-c/other-1b"}])
    assert by_name(checks(bad, None, expected, LIMITS))["model identity"][0] == "fail"


def test_a_server_that_lists_more_than_one_model_fails_identity():
    result, detail = by_name(checks(five(), [call()], EXPECTED, LIMITS,
                                    served={"coding": 1, "fast": 2}))["model identity"]
    assert result == "fail" and "fast" in detail and "2" in detail


def test_identity_is_not_tried_without_an_answer_and_not_offered_without_models():
    assert by_name(checks(five(), [], EXPECTED, LIMITS))["model identity"][0] == "not tried"
    assert by_name(checks(five(), None, {}, LIMITS))["model identity"][0] == "not offered"


# --- limits --------------------------------------------------------------------------------

def test_limits_pass_when_time_caps_and_thinking_are_as_set():
    log = [call(thinking=True),
           call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, thinking=False)]
    limits = Limits(seconds=600, thinking={"local-coding": True, "local-fast": False})
    assert by_name(checks(five(), log, EXPECTED, limits))["limits"][0] == "pass"


def test_a_call_over_its_output_cap_fails_limits():
    result, detail = by_name(checks(five(), [call(completion=5000, cap=4000)], EXPECTED,
                                    LIMITS))["limits"]
    assert result == "fail" and "cap" in detail


def test_thinking_set_off_but_used_fails_limits():
    log = [call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, thinking=True)]
    limits = Limits(seconds=600, thinking={"local-fast": False})
    result, detail = by_name(checks(five(), log, EXPECTED, limits))["limits"]
    assert result == "fail" and "thinking" in detail


def test_a_task_that_ran_past_its_limit_fails_limits():
    results = five()
    results[0] = task("t1", seconds=900.0)
    result, detail = by_name(checks(results, [call()], EXPECTED, LIMITS))["limits"]
    assert result == "fail" and "t1" in detail


def test_a_task_stopped_at_its_limit_shows_the_limit_works():
    results = five()
    results[0] = task("t1", ended=False, note="stopped after 600 seconds", seconds=600.4)
    assert by_name(checks(results, [call()], EXPECTED, LIMITS))["limits"][0] == "pass"


def test_limits_are_not_tried_when_no_call_shows_a_cap_or_the_thinking():
    found = by_name(checks(five(), [call(cap=None)], EXPECTED, LIMITS))["limits"]
    assert found[0] == "not tried" and "cap" in found[1]
    limits = Limits(seconds=600, thinking={"local-fast": False})
    assert by_name(checks(five(), [call()], EXPECTED, limits))["limits"][0] == "not tried"


# --- subagent model name -------------------------------------------------------------------

def helper_run(models=(), calls=(), started=2000.0, seconds=50.0):
    return task(HELPER_ID, models=models, calls=calls, started=started, seconds=seconds)


def test_the_helper_name_that_reaches_the_gateway_unchanged_passes():
    log = [call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, at=2001.0),
           call(asked="local-coding", at=2010.0)]
    found = by_name(checks([*five(), helper_run()], log, EXPECTED, LIMITS,
                           helper="local-coding"))["subagent model name"]
    assert found[0] == "pass" and "local-coding" in found[1]


def test_a_call_with_the_helper_name_outside_the_helper_run_does_not_count():
    log = [call(asked="local-coding", at=1001.0),
           call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, at=2001.0)]
    found = by_name(checks([*five(), helper_run()], log, EXPECTED, LIMITS,
                           helper="local-coding"))["subagent model name"]
    assert found[0] == "not tried"


def test_a_helper_name_the_tool_used_but_the_gateway_never_got_fails():
    log = [call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, at=2001.0)]
    found = by_name(checks([*five(), helper_run(models=["local-fast", "local-coding"])], log,
                           EXPECTED, LIMITS, helper="local-coding"))["subagent model name"]
    assert found[0] == "fail"


def test_without_the_gateway_the_helper_answers_must_come_from_its_model():
    expected = {CODER: CODER, QUICK: QUICK}
    good = helper_run(calls=[{"answered": CODER}, {"answered": QUICK, "helper": True}])
    assert by_name(checks([*five(), good], None, expected, LIMITS,
                          helper=QUICK))["subagent model name"][0] == "pass"
    bad = helper_run(calls=[{"answered": CODER, "helper": True}])
    assert by_name(checks([*five(), bad], None, expected, LIMITS,
                          helper=QUICK))["subagent model name"][0] == "fail"
    none = helper_run(calls=[{"answered": CODER}])
    assert by_name(checks([*five(), none], None, expected, LIMITS,
                          helper=QUICK))["subagent model name"][0] == "not tried"


def test_the_subagent_check_is_not_offered_without_a_helper():
    found = by_name(checks(five(), [call()], EXPECTED, LIMITS))
    assert found["subagent model name"][0] == "not offered"
    assert list(found) == ["multi-step tool use", "model identity", "limits",
                           "subagent model name"]


# --- fix round 1 ---------------------------------------------------------------------------

def test_multi_step_is_not_tried_when_not_all_five_tasks_ran():
    found = by_name(checks([task("t1")], [call()], EXPECTED, LIMITS, all_tasks=False))
    assert found["multi-step tool use"] == ("not tried", "one task only: run all five")


def test_the_tools_own_count_is_not_proof_of_the_helper_model():
    expected = {CODER: CODER, QUICK: QUICK}
    counted = helper_run(models=[CODER, QUICK], calls=[{"answered": CODER, "asked": CODER}])
    found = by_name(checks([*five(), counted], None, expected, LIMITS,
                           helper=QUICK))["subagent model name"]
    assert found == ("not tried", f"the tool counts {QUICK}; no answer of the helper is in "
                                  "its output")


def test_without_the_gateway_each_answer_is_compared_with_the_model_asked():
    expected = {CODER: CODER, QUICK: QUICK}
    good = five(calls=[{"asked": CODER, "answered": CODER}])
    assert by_name(checks(good, None, expected, LIMITS))["model identity"][0] == "pass"
    swapped = five(calls=[{"asked": CODER, "answered": QUICK}])
    result, detail = by_name(checks(swapped, None, expected, LIMITS))["model identity"]
    assert result == "fail" and "5 of 5" in detail


# --- final fix wave ------------------------------------------------------------------------

def test_a_helper_name_replaced_by_another_name_of_the_same_model_fails():
    # The helper has its own name. If only the coding name reaches the gateway while the
    # helper runs, the tool changed the name (an alias that maps to the same model).
    expected = {**EXPECTED, "local-helper": CODER}
    log = [call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, at=2001.0),
           call(asked="local-coding", at=2010.0)]
    result, detail = by_name(checks([*five(), helper_run()], log, expected, LIMITS,
                                    helper="local-helper"))["subagent model name"]
    assert result == "fail" and "local-coding" in detail and "local-helper" in detail


def test_the_helper_name_itself_in_the_helper_run_passes():
    expected = {**EXPECTED, "local-helper": CODER}
    log = [call(asked="local-fast", deployment=f"h/{QUICK}", answered=QUICK, at=2001.0),
           call(asked="local-helper", at=2010.0)]
    found = by_name(checks([*five(), helper_run()], log, expected, LIMITS,
                           helper="local-helper"))
    assert found["subagent model name"][0] == "pass"
    assert found["model identity"][0] == "pass"


def test_a_log_that_could_not_be_read_is_not_tried_never_fail():
    why = "the gateway's log could not be read"
    found = by_name(checks([*five(), helper_run(models=["local-fast", "local-helper"])], None,
                           {**EXPECTED, "local-helper": CODER}, LIMITS, helper="local-helper",
                           log_problem=why))
    for what in ("model identity", "limits", "subagent model name"):
        assert found[what] == ("not tried", why), what


def test_a_server_whose_model_list_could_not_be_read_is_not_tried():
    result, detail = by_name(checks(five(), [call()], EXPECTED, LIMITS,
                                    served={"coding": -1, "fast": 1}))["model identity"]
    assert result == "not tried" and "coding" in detail and "could not be read" in detail
    result, _ = by_name(checks(five(), [call()], EXPECTED, LIMITS,
                               served={"coding": -1, "fast": 2}))["model identity"]
    assert result == "fail"
