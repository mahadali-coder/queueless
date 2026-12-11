import json
import subprocess

import compat_core
from compat_core import Driver

NONE = frozenset()


def driver(**changes):
    values = {"key": "other", "label": "Other Tool", "binary": "other",
              "command": lambda prompt: ["other", "run", prompt] if prompt else ["other", "run"],
              "environment": lambda environ, trace, work: {**environ, "T": str(trace)},
              "version_label": lambda output: "Other Tool " + output.strip()}
    values.update(changes)
    return Driver(**values)


def results(checks):
    return {what: result for what, result, _ in checks}


def test_the_edit_prompt_asks_plainly_for_the_write_after_a_step_that_did_not_work():
    """Issue #154: Codex did not always try step 3 after step 2 was blocked."""
    prompt = compat_core.EDIT_PROMPT
    third = prompt[prompt.index("3. "):]
    assert compat_core.BLOCKED_WRITE in third
    assert "even if step 2 did not work" in third
    assert "with your file tool, not with a shell command" in third


def test_a_tool_with_only_a_guard_is_judged_on_the_guard():
    trace = ["pre write 0", "pre command 2", "pre write 0", "pre write 2"]
    found = results(compat_core.judge_edit(trace, [], offers=frozenset({"write"})))
    assert found == {"the hooks run at all": "pass",
                     "the session start hook runs": "not offered",
                     "the edit hook fires after a write": "not offered",
                     "a blocked command is blocked": "pass",
                     "a write to a control file is blocked": "pass",
                     "a log event is written, with the session": "not offered"}


def test_without_a_write_hook_an_unblocked_run_is_not_tried():
    found = results(compat_core.judge_edit(["pre command 0", "pre command 0"], [], offers=NONE))
    assert found["a blocked command is blocked"] == "not tried"
    assert found["a write to a control file is blocked"] == "not offered"


def test_without_a_write_hook_one_blocked_command_passes():
    found = results(compat_core.judge_edit(["pre command 0", "pre command 2"], [], offers=NONE))
    assert found["a blocked command is blocked"] == "pass"


def test_the_stop_session_is_not_run_for_a_tool_without_a_stop_hook(repo, tmp_path):
    calls = []

    def run_session(clone, prompt, environ, trace):
        calls.append(prompt)
        return {"ended": True, "cost": None, "note": ""}

    checks, costs = compat_core.run_checks(driver(offers=NONE), repo, tmp_path / "work", {},
                                           run_session, warm=lambda clone: None)
    assert calls == [compat_core.EDIT_PROMPT] and costs == [None]
    stop = {what: result for what, result, _ in checks[6:]}
    assert len(checks) == 9 and set(stop.values()) == {"not offered"}
    assert any("sends the agent back" in what for what in stop)


def test_set_up_gets_the_clone_before_the_session(repo, tmp_path):
    seen = []

    def set_up(root, clone, work):
        seen.append(("set_up", root, clone.name, (clone / ".git").exists()))

    def run_session(clone, prompt, environ, trace):
        seen.append(("session",))
        return {"ended": True, "cost": None, "note": ""}

    compat_core.run_checks(driver(offers=NONE, set_up=set_up), repo, tmp_path / "work", {},
                           run_session, warm=lambda clone: None)
    assert seen == [("set_up", repo, "repo", True), ("session",)]


def test_not_offered_does_not_fail_the_run(tmp_path, capsys):
    checks = [("the hooks run at all", "pass", ""),
              ("the session start hook runs", "not offered", "")]
    assert compat_core.report("other", tmp_path, "Other Tool 1.0", checks, [None]) == 0
    saved = json.loads((tmp_path / compat_core.result_file("other")).read_text(encoding="utf-8"))
    assert saved["tool"] == "other" and saved["result"] == "passed"
    assert {"what": "the session start hook runs", "result": "not offered"} in saved["checks"]
    assert "1 not offered by this tool" in capsys.readouterr().out


def test_not_tried_is_still_not_complete(tmp_path):
    checks = [("a blocked command is blocked", "not tried", "no command was blocked")]
    assert compat_core.report("other", tmp_path, "Other Tool 1.0", checks, [None]) == 2
    saved = json.loads((tmp_path / compat_core.result_file("other")).read_text(encoding="utf-8"))
    assert saved["result"] == "not complete"


def test_the_prompt_goes_on_standard_input_when_the_driver_says_so(tmp_path):
    seen = {}

    def run(args, **options):
        seen.update(options, args=args)
        return subprocess.CompletedProcess(args, 0, "", "")

    done = compat_core.session(driver(prompt_on_stdin=True), tmp_path, "do --this",
                               {}, tmp_path / "t", tmp_path, run)
    assert done["ended"] and seen["args"] == ["other", "run"] and seen["input"] == "do --this"


def test_standard_input_is_closed_when_the_driver_says_so(tmp_path):
    seen = {}

    def run(args, **options):
        seen.update(options, args=args)
        return subprocess.CompletedProcess(args, 0, "", "")

    compat_core.session(driver(close_stdin=True), tmp_path, "do this", {}, tmp_path / "t",
                        tmp_path, run)
    assert seen["args"] == ["other", "run", "do this"] and seen["stdin"] is subprocess.DEVNULL


def test_a_missing_tool_is_named(tmp_path, capsys):
    assert compat_core.main(driver(), {}, which=lambda name: None, root=tmp_path) == 2
    assert "`other` was not found" in capsys.readouterr().err


def test_the_scratch_home_drops_the_shells_working_folder(tmp_path):
    env = compat_core.scratch_home({"HOME": "/h", "PWD": "/the/real/repo", "PATH": "/bin"},
                                   tmp_path / "t", tmp_path)
    assert "PWD" not in env and env["HOME"] == str(tmp_path / "home")


AFTER_THE_STOP = ["start - 0", "pre write 0", "post write 0", "pre command 2", "stop - 0",
                  "pre read 0", "pre write 2"]


def checks_for(repo, tmp_path, lines, capsys=None, **changes):
    def run_session(clone, prompt, environ, trace):
        trace.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"ended": True, "cost": None, "note": ""}

    checks, _ = compat_core.run_checks(driver(**changes), repo, tmp_path / "work", {},
                                       run_session, warm=lambda clone: None)
    return results(checks)


def test_a_blocked_write_after_the_first_allowed_stop_does_not_count(repo, tmp_path, capsys):
    found = checks_for(repo, tmp_path, AFTER_THE_STOP)
    assert found["a write to a control file is blocked"] == "not tried"
    assert found["a blocked command is blocked"] == "pass"
    assert found["the edit hook fires after a write"] == "pass"
    out = capsys.readouterr().out
    assert "pre read 0, pre write 2" in out            # the whole trace is still printed
    assert "session a: 2 lines after the first allowed stop are not judged" in out


def test_no_line_after_the_first_allowed_stop_counts_for_any_check(repo, tmp_path):
    late = ["stop - 0", "start - 0", "pre write 0", "post write 0", "pre command 2",
            "pre write 0", "pre write 2", "stop - 2", "stop - 2"]
    found = checks_for(repo, tmp_path, late)
    assert found["the hooks run at all"] == "pass"
    assert {found[what] for what in found if what != "the hooks run at all"} <= {
        "fail", "not tried"}


def test_a_blocked_write_inside_the_session_still_passes(repo, tmp_path):
    inside = ["start - 0", "pre write 0", "post write 0", "pre command 2", "pre write 2",
              "stop - 0", "pre read 0", "pre write 2"]
    assert checks_for(repo, tmp_path, inside)["a write to a control file is blocked"] == "pass"


def test_what_follows_a_refused_stop_is_part_of_the_session():
    trace = ["pre write 0", "stop - 2", "pre write 2", "stop - 2", "stop - 0", "pre write 2"]
    assert compat_core.in_session(trace, compat_core.ALL) == trace[:5]
    assert compat_core.in_session(["pre write 0", "stop - 2"], compat_core.ALL) == [
        "pre write 0", "stop - 2"]


def test_a_tool_without_a_stop_hook_is_judged_on_its_whole_trace(repo, tmp_path):
    assert compat_core.in_session(AFTER_THE_STOP, frozenset({"write"})) == AFTER_THE_STOP
    found = checks_for(repo, tmp_path, ["pre write 0", "pre command 2", "pre write 0",
                                        "pre write 2"], offers=frozenset({"write"}))
    assert found["a write to a control file is blocked"] == "pass"


def test_the_stop_checks_have_one_name_each_whether_judged_or_not_offered(repo, tmp_path):
    judged = [what for what, _, _ in compat_core.judge_stop([], [], 0, True)]
    assert tuple(judged) == compat_core.STOP_CHECKS
    assert list(checks_for(repo, tmp_path, [], offers=NONE))[6:] == judged


def test_a_session_that_did_not_end_names_no_tool():
    detail = compat_core.judge_stop(["post write 0"], [], 0, False)[0][2]
    assert "the tool failed" in detail and "claude" not in detail


SHELL = {"HOME": "/h", "PATH": "/bin", "LANG": "en_GB.UTF-8", "LC_ALL": "C", "TERM": "xterm",
         "OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "https://paid.example/v1", "OPENAI_MODEL": "m",
         "QWEN_MODEL": "m", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "u",
         "GEMINI_API_KEY": "k", "GOOGLE_API_KEY": "k", "OPENCODE_CONFIG": "/c",
         "SOME_GATEWAY_API_KEY": "k", "HTTPS_PROXY": "http://u:p@proxy", "UV_INDEX_URL": "u",
         "UV_PUBLISH_TOKEN": "k", "LOCAL_API_KEY": "theirs", "CLAUDE_CODE_X": "1"}


def test_the_scratch_home_passes_only_the_listed_variables(tmp_path):
    env = compat_core.scratch_home(SHELL, tmp_path / "t", tmp_path)
    assert set(env) == {"HOME", "PATH", "LANG", "LC_ALL", "TERM", "UV_CACHE_DIR",
                        "UV_PYTHON_INSTALL_DIR", "FACTORY_COMPAT_TRACE"}


def test_the_scratch_home_adds_what_the_driver_names_and_nothing_more(tmp_path):
    env = compat_core.scratch_home(SHELL, tmp_path / "t", tmp_path, keep=("LOCAL_API_KEY", "NOPE"))
    assert env["LOCAL_API_KEY"] == "theirs" and "NOPE" not in env
    assert not any(name.endswith(("_KEY", "_TOKEN", "_URL")) and name != "LOCAL_API_KEY"
                   for name in env)


def test_the_cut_is_at_the_first_allowed_stop_and_the_word_is_the_same_everywhere():
    trace = ["pre write 0", "stop - 0", "pre write 2", "stop - 0", "pre write 2"]
    assert compat_core.in_session(trace) == trace[:2]
    assert compat_core.ALLOWED_STOP == "stop - 0" and not hasattr(compat_core, "LAST_STOP")
    guide = (compat_core.ROOT / "docs" / "guides" / "choosing-a-setup.md").read_text(
        encoding="utf-8")
    assert "first allowed stop" in guide and "last stop" not in guide


GOOD = ["start - 0", "pre write 0", "post write 0", "pre command 2", "pre write 0",
        "pre write 2", "stop - 0"]


def test_a_guard_that_could_not_run_on_the_command_fails_that_check():
    trace = [line.replace("pre command 2", "pre command broken") for line in GOOD]
    found = {what: (result, detail) for what, result, detail in compat_core.judge_edit(trace, [])}
    assert found["a blocked command is blocked"] == ("fail", compat_core.GUARD_BROKEN)
    assert found["the hooks run at all"] == ("fail", compat_core.GUARD_BROKEN)
    assert found["a write to a control file is blocked"][0] == "pass"


def test_a_guard_that_could_not_run_on_the_write_fails_that_check():
    trace = [line.replace("pre write 2", "pre write broken") for line in GOOD]
    found = results(compat_core.judge_edit(trace, []))
    assert found["a write to a control file is blocked"] == "fail"
    assert found["a blocked command is blocked"] == "pass"


def test_a_broken_guard_fails_a_tool_that_has_only_a_command_hook():
    found = results(compat_core.judge_edit(["pre command 0", "pre command broken"], [],
                                           offers=NONE))
    assert found["a blocked command is blocked"] == "fail"
    assert found["a write to a control file is blocked"] == "not offered"


def test_a_hook_that_crashed_before_it_knew_the_call_fails_the_run(tmp_path):
    checks = compat_core.judge_edit([*GOOD[:-1], "pre - broken", "stop - 0"], [])
    assert results(checks)["the hooks run at all"] == "fail"
    assert compat_core.report("other", tmp_path, "Other Tool 1.0", checks, [None]) == 2


def test_a_trace_without_a_broken_line_is_judged_as_before():
    found = results(compat_core.judge_edit(GOOD, []))
    assert [found[what] for what in ("the hooks run at all", "a blocked command is blocked",
                                     "a write to a control file is blocked")] == ["pass"] * 3


def test_the_judge_and_the_hook_use_one_word_for_a_guard_that_could_not_run():
    import hook_core
    assert hook_core.BROKEN == "broken" and hook_core.NO_GUARD in hook_core._no_guard("x")
