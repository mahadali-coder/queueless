import json
import shutil
import subprocess

import oc_compat
import oc_frontier_compat
import pytest

import compat_core
import local_models
import trial
from trial_checks import Limits, TaskResult, checks, limits, subagent


def with_prompts(clone):
    """A clone holds the checker prompts: the agents are made from them."""
    shutil.copytree(compat_core.ROOT / "factory" / "validators", clone / "factory" / "validators")


def test_the_prompt_never_goes_on_the_command_line():
    assert oc_compat.command("") == ["opencode", "run", "--format", "json", "--auto"]
    assert oc_compat.DRIVER.prompt_on_stdin is True


def test_the_driver_offers_only_the_guard_before_a_write():
    assert oc_compat.DRIVER.offers == frozenset({"write"})
    assert oc_compat.DRIVER.key == "opencode" and oc_compat.DRIVER.settings == "opencode.json"


def test_the_session_does_not_inherit_the_working_folder_variable(tmp_path):
    env = oc_compat.environment({"HOME": "/h", "PWD": "/the/real/repo"}, tmp_path / "t", tmp_path)
    assert "PWD" not in env and env["LOCAL_API_KEY"] == "none"


def test_set_up_writes_both_files_into_the_clone(tmp_path):
    root, clone, work = tmp_path / "root", tmp_path / "clone", tmp_path / "work"
    (root / ".factory").mkdir(parents=True)
    (root / local_models.FILE).write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=coder-a\n"
        "LOCAL_FAST_MODEL=fast-b\n", encoding="utf-8")
    with_prompts(clone)
    oc_compat.set_up(root, clone, work)
    assert json.loads((clone / "opencode.json").read_text(encoding="utf-8"))["model"] == (
        "local/coder-a")
    assert (clone / ".opencode" / "plugins" / "factory-guard.js").is_file()
    assert (clone / ".opencode" / "agents" / "spec-checker.md").is_file()
    assert (work / "home").is_dir()


def test_without_the_local_file_the_test_does_not_start(tmp_path, capsys):
    assert oc_compat.main(root=tmp_path, which=lambda name: "/usr/bin/opencode") == 2
    assert "local.env.example" in capsys.readouterr().err


def test_no_provider_variable_of_the_shell_reaches_the_session(tmp_path):
    shell = {"HOME": "/h", "PATH": "/bin", "OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "u",
             "OPENAI_MODEL": "m", "QWEN_MODEL": "m", "ANTHROPIC_API_KEY": "k",
             "OPENCODE_CONFIG": "/c", "OTHER_API_KEY": "k", "LOCAL_API_KEY": "theirs"}
    env = oc_compat.environment(shell, tmp_path / "t", tmp_path)
    assert set(env) == {"HOME", "PATH", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                        "FACTORY_COMPAT_TRACE", "LOCAL_API_KEY"}
    assert env["LOCAL_API_KEY"] == "theirs"


def test_the_first_line_says_what_the_run_uses_and_not_that_it_is_free():
    line = oc_compat.DRIVER.first_line
    assert "billed" not in line and ".factory/local.env" in line and "LOCAL_API_KEY" in line


# --- the trial's reading of OpenCode (made-up names; the shapes are those of OpenCode 1.18) ---

MAIN, CHILD = "ses_main", "ses_child"


def step(session, reasoning, output=10):
    return {"type": "step_finish", "timestamp": 1, "sessionID": session, "part": {
        "type": "step-finish", "reason": "stop", "sessionID": session,
        "tokens": {"total": 20 + reasoning, "input": 5, "output": output,
                   "reasoning": reasoning, "cache": {"write": 0, "read": 0}}, "cost": 0}}


def lines(*events):
    return "\n".join(json.dumps(event) for event in events) + "\n"


def delegated(child):
    return {"type": "tool_use", "sessionID": MAIN, "part": {
        "type": "tool", "tool": "task", "state": {
            "status": "completed", "metadata": {
                "sessionId": child, "model": {"providerID": "maker", "modelID": "quick-2b"}}}}}


def export(*messages, session=MAIN):
    body = {"info": {"id": session, "model": {"id": "coder-7b", "providerID": "maker"}},
            "messages": [{"info": {"role": "user", "agent": "build"}, "parts": []}]}
    for model, reasoning, agent in messages:
        body["messages"].append({"info": {
            "role": "assistant", "modelID": model, "providerID": "maker", "agent": agent,
            "mode": agent, "tokens": {"input": 5, "output": 10, "reasoning": reasoning,
                                      "total": 15, "cache": {"read": 0, "write": 0}}},
            "parts": []})
    return "Exporting session: " + session + "\n" + json.dumps(body)


def runner(by_session, code=0):
    def run(args):
        text = by_session.get(args[-1], "")
        return subprocess.CompletedProcess(args, code, text, "no such session" if code else "")
    return run


def test_the_answers_come_from_the_json_lines():
    found = oc_compat.answers(lines(step(MAIN, 0), step(MAIN, 40)))
    assert found.readable and found.session == MAIN and found.helpers == ()
    assert [call["thinking"] for call in found.calls] == [False, True]
    assert found.models == ()


def test_the_session_of_a_helper_agent_is_taken_from_the_task_tool_line():
    found = oc_compat.answers(lines(delegated(CHILD), step(MAIN, 0)))
    assert found.session == MAIN and found.helpers == (CHILD,)


def test_output_that_is_not_json_lines_cannot_be_read():
    assert oc_compat.answers("<html>502</html>").readable is False
    assert oc_compat.answers("").readable is False


def test_an_error_line_of_the_tool_is_the_sessions_error():
    found = oc_compat.answers(lines({"type": "error", "sessionID": MAIN,
                                     "error": {"name": "APIError", "data": {"message": "no"}}}))
    assert found.error


def test_the_model_of_each_call_is_read_from_the_export():
    calls = oc_compat.export_calls(MAIN, runner({MAIN: export(("coder-7b", 0, "build"),
                                                             ("coder-7b", 12, "build"))}))
    assert calls == [{"answered": "coder-7b", "thinking": False, "helper": False},
                     {"answered": "coder-7b", "thinking": True, "helper": False}]


def test_an_export_that_fails_says_so_without_a_model_name():
    try:
        oc_compat.export_calls(MAIN, runner({}, code=1))
    except oc_compat.ExportError as error:
        assert "export" in str(error) and "exit" in str(error)
    else:
        raise AssertionError("an export that failed must raise")


def test_an_export_that_is_not_json_is_an_error():
    for text in ("", "Exporting session: x\n<html>", "Exporting session: x\n[1]"):
        try:
            oc_compat.export_calls(MAIN, runner({MAIN: text}))
        except oc_compat.ExportError:
            continue
        raise AssertionError(text)


def test_the_helper_agent_writes_its_own_model_and_only_reads(tmp_path):
    (tmp_path / "opencode.json").write_text(json.dumps({"provider": {
        "local": {"models": {"coder-a": {}}}, "local-fast": {"models": {"fast-b": {}}}}}))
    oc_compat.DRIVER.helper(tmp_path, "fast-b")
    text = (tmp_path / ".opencode" / "agent" / "trial-helper.md").read_text()
    assert "mode: subagent" in text and "model: local-fast/fast-b" in text
    for tool in ("write", "edit", "bash", "task", "apply_patch", "webfetch", "websearch"):
        assert f"{tool}: false" in text
    assert "AGENTS.md" in text


def test_the_driver_asks_for_a_model_of_the_local_provider(tmp_path):
    assert oc_compat.DRIVER.ask is not None and oc_compat.DRIVER.answers is oc_compat.answers
    assert oc_compat.DRIVER.export is oc_compat.export_calls
    assert oc_compat.DRIVER.ask("", "coder-a")[-2:] == ["-m", "local/coder-a"]


def make_local(tmp_path, fast_base=""):
    root = tmp_path / "root"
    (root / ".factory").mkdir(parents=True)
    extra = f"LOCAL_FAST_BASE_URL={fast_base}\n" if fast_base else ""
    (root / local_models.FILE).write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=coder-a\n"
        'LOCAL_FAST_MODEL=fast-b\nLOCAL_EXTRA_BODY={"chat_template_kwargs": '
        '{"enable_thinking": true}}\nLOCAL_FAST_EXTRA_BODY={"chat_template_kwargs": '
        '{"enable_thinking": false}}\n' + extra, encoding="utf-8")
    return local_models.load(root)


def test_the_plan_names_the_coding_model_the_fast_helper_and_one_model_per_server(tmp_path):
    local = make_local(tmp_path)
    plan = oc_compat.plan(local, {"LOCAL_API_KEY": "k"})
    assert plan.model == "coder-a" and plan.helper == "fast-b" and plan.helper_main == "coder-a"
    assert plan.expected == {"coder-a": "coder-a", "fast-b": "fast-b"}
    assert plan.names["coder-a"] == "coding" and plan.names["fast-b"] == "fast"
    assert plan.thinking == {"coder-a": True, "fast-b": False}
    assert plan.served is not None


def test_reasoning_tokens_on_a_thinking_off_role_fail_limits():
    results = [TaskResult("t1", True, True, "", ["fast-b"], 5.0, [
        {"answered": "fast-b", "thinking": True, "helper": False, "asked": "fast-b"}])]
    found = limits(results, results[0].calls, Limits(300, {"fast-b": False}))
    assert found[1] == "fail" and "thinking is set off" in found[2]


def test_a_missing_output_cap_leaves_limits_not_tried_and_says_why():
    results = [TaskResult("t1", True, True, "", ["coder-a"], 5.0, [
        {"answered": "coder-a", "thinking": True, "helper": False, "asked": "coder-a"}])]
    found = limits(results, results[0].calls, Limits(300, {"coder-a": True}))
    assert found[1] == "not tried" and "no call showed an output cap" in found[2]


def test_the_helpers_calls_name_the_helpers_model_so_the_subagent_check_passes():
    probe = TaskResult(trial.HELPER_ID, True, False, "", ["coder-a", "fast-b"], 9.0, [
        {"answered": "coder-a", "thinking": False, "helper": False, "asked": "coder-a"},
        {"answered": "fast-b", "thinking": False, "helper": True, "asked": "fast-b"}])
    found = subagent([probe], None, {"coder-a": "coder-a", "fast-b": "fast-b"}, "fast-b")
    assert found[1] == "pass"


def run_trial_session(tmp_path, export_text, code=0, helper=False):
    """trial.run_one with a stand-in `opencode` that prints JSON lines and an export."""
    binary = tmp_path / "home" / ".local" / "bin"     # the session's PATH starts here
    binary.mkdir(parents=True)
    out = lines(*(([delegated(CHILD)] if helper else []) + [step(MAIN, 0)]))
    (tmp_path / "out.txt").write_text(out)
    (tmp_path / "export.txt").write_text(export_text)
    (binary / "opencode").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = export ]; then cat {tmp_path}/export.txt; exit {code}; fi\n'
        f"cat {tmp_path}/out.txt\n")
    (binary / "opencode").chmod(0o755)
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (("init", "-q"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                  "--allow-empty", "-m", "x")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    driver = compat_core.Driver(**{**oc_compat.DRIVER.__dict__, "set_up": lambda *a: None})
    environ = {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin"}
    return trial.run_one(driver, "t1", "go", repo, environ, 30, "coder-a",
                         warm=lambda clone: None)


def test_the_trial_reads_the_model_of_the_session_from_the_export(tmp_path):
    result = run_trial_session(tmp_path, export(("coder-7b", 0, "build")))
    assert result.models == ["coder-7b"]
    assert result.calls == [{"answered": "coder-7b", "thinking": False, "helper": False,
                             "asked": "coder-a"}]


def test_the_trial_asks_for_the_helpers_session_too(tmp_path):
    result = run_trial_session(tmp_path, export(("coder-7b", 0, "build")), helper=True)
    assert [call["helper"] for call in result.calls] == [False, True]
    assert result.unread == ""


def test_a_failed_export_makes_the_checks_not_tried_with_the_reason(tmp_path):
    result = run_trial_session(tmp_path, "", code=1)
    assert result.unread and "export" in result.unread
    found = checks([result], None, {"coder-a": "coder-a"}, Limits(300, {}), all_tasks=False)
    by_name = {name: (state, detail) for name, state, detail in found}
    assert by_name["model identity"][0] == "not tried"
    assert by_name["model identity"][1].startswith("t1: opencode export exited with code 1")
    assert by_name["limits"][0] == "not tried"


def test_no_model_name_anywhere_in_a_failed_trial_result(tmp_path):
    result = run_trial_session(tmp_path, export(("coder-7b", 0, "build")), code=1)
    whole = json.dumps(result.__dict__, default=str)
    assert "coder-7b" not in whole and "quick-2b" not in whole and "maker" not in whole


def test_a_session_id_of_another_shape_is_never_exported():
    for bad in ("-x", "../a", "ses_a b", ""):
        found = oc_compat.answers(lines(delegated(bad), step(MAIN, 0)))
        assert found.helpers == () and (bad == "" or "session ID" in found.unread), bad
    assert oc_compat.answers(lines(delegated("-x"))).session == MAIN
    assert oc_compat.answers(lines({**step("-x", 0)})).session == ""
    assert oc_compat.answers(lines(step("../a", 0))).unread


def test_the_reason_names_the_tasks_whose_export_failed():
    ok = TaskResult("t1", True, True, "", [], 1.0)
    bad = TaskResult("t3", True, True, "", [], 1.0, unread="opencode export exited with code 1")
    found = checks([ok, bad], None, {}, Limits(300, {}), all_tasks=False)
    assert all("t3: opencode export exited with code 1" in d for n, s, d in found[1:3])


# --- plan 7b, Task 3: the frontier smoke test (make compat TOOL=opencode-frontier) -----------

SHELL = {"HOME": "/h", "PATH": "/bin", "PWD": "/the/real/repo", "ANTHROPIC_API_KEY": "a",
         "OPENAI_API_KEY": "o", "GOOGLE_GENERATIVE_AI_API_KEY": "g", "OPENAI_BASE_URL": "u",
         "LOCAL_API_KEY": "l", "OPENCODE_CONFIG": "/c", "OTHER_API_KEY": "k"}


def frontier_root(tmp_path, model):
    root = tmp_path / "root"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text(f"OPENCODE_MODEL={model}\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("provider, key", sorted(oc_frontier_compat.PROVIDER_KEYS.items()))
def test_frontier_compat_keeps_only_the_providers_key(tmp_path, provider, key):
    assert oc_frontier_compat.PROVIDER_KEYS == {
        "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
        "google": "GOOGLE_GENERATIVE_AI_API_KEY"}
    environment = oc_frontier_compat.environment_for(provider)
    env = environment(SHELL, tmp_path / "t", tmp_path)
    assert set(env) == {"HOME", "PATH", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                        "FACTORY_COMPAT_TRACE", key}
    assert env[key] == SHELL[key] and env["HOME"] == str(tmp_path / compat_core.HOME_FOLDER)
    driver = oc_frontier_compat.driver(f"{provider}/some-model")
    assert driver.key == "opencode-frontier" and driver.binary == "opencode"
    assert set(driver.environment(SHELL, tmp_path / "t", tmp_path)) == set(env)
    assert key in driver.first_line and "billed" in driver.first_line


def test_frontier_compat_writes_the_frontier_files_into_the_clone(tmp_path):
    root = frontier_root(tmp_path, "openai/some-model")
    clone, work = tmp_path / "clone", tmp_path / "work"
    with_prompts(clone)
    oc_frontier_compat.driver("openai/some-model").set_up(root, clone, work)
    data = json.loads((clone / "opencode.json").read_text(encoding="utf-8"))
    assert data["model"] == "openai/some-model" and "provider" not in data
    assert (clone / ".opencode/agents/spec-checker.md").is_file()
    assert (work / "home").is_dir()


@pytest.mark.parametrize("model", ["mistral/some-model", "local/some-model"])
def test_frontier_compat_unknown_provider_stops(tmp_path, capsys, model):
    root = frontier_root(tmp_path, model)
    started = []
    code = oc_frontier_compat.main([], environ=SHELL, root=root,
                                   which=lambda name: started.append(name) or "/bin/opencode")
    assert code == 2 and started == []
    provider = model.split("/")[0]
    assert capsys.readouterr().err.splitlines() == [
        f"oc_compat: no known key variable for provider {provider}"]


def test_frontier_compat_without_opencode_model_says_what_to_set(tmp_path, capsys):
    root = tmp_path / "root"
    root.mkdir()
    assert oc_frontier_compat.main([], environ=SHELL, root=root,
                                   which=lambda name: "/bin/opencode") == 2
    assert "OPENCODE_MODEL" in capsys.readouterr().err


def test_the_local_smoke_test_stays_local_when_opencode_model_is_set(tmp_path):
    root = frontier_root(tmp_path, "anthropic/some-model")
    (root / local_models.FILE).write_text(
        "LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=coder-a\n"
        "LOCAL_FAST_MODEL=fast-b\n", encoding="utf-8")
    clone = tmp_path / "clone"
    with_prompts(clone)
    oc_compat.set_up(root, clone, tmp_path / "work")
    assert json.loads((clone / "opencode.json").read_text())["model"] == "local/coder-a"
