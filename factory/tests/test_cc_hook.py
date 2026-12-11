import json
import os
import stat
import subprocess
from pathlib import Path

import cc_hook
import pytest


def bash(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "s1"}


def write(path, tool="Write"):
    return {"tool_name": tool, "tool_input": {"file_path": str(path), "content": "x"},
            "session_id": "s1"}


def env(**extra):
    """The test's own environment, without the variable under test unless it is given."""
    base = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    base.update(extra)
    return base


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    (folder / ".claude").mkdir(parents=True)
    return folder


def test_a_bash_call_becomes_a_command():
    assert cc_hook.guard_input(bash("git status")) == {"tool": "command", "command": "git status"}


@pytest.mark.parametrize("tool", ["Write", "Edit", "NotebookEdit"])
def test_a_file_tool_becomes_a_write(tool):
    assert cc_hook.guard_input(write("a.py", tool)) == {"tool": "write", "path": "a.py"}


def test_other_shapes_of_input():
    notebook = {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "n.ipynb"}}
    assert cc_hook.guard_input(notebook) == {"tool": "write", "path": "n.ipynb"}
    assert cc_hook.guard_input({"tool_name": "Grep", "tool_input": {"pattern": "x"}}) == {
        "tool": "read", "path": ".", "search": True}         # #344: the agent's folder
    assert cc_hook.guard_input({"tool_name": "Bash", "tool_input": "not an object"}) == {
        "tool": "command", "command": ""}
    assert cc_hook.guard_input({"tool_name": "Read", "tool_input": {"file_path": "a"}}) == {
        "tool": "read", "path": "a"}


def test_pre_blocks_a_force_push_with_the_reason_of_the_guard(repo, home):
    code, out, err = cc_hook.pre(bash("git push --force origin main"), repo, env(), home)
    assert (code, out) == (2, "")
    assert err.startswith("guard: ")


def test_pre_allows_a_harmless_command(repo, home):
    assert cc_hook.pre(bash("git status"), repo, env(), home) == (0, "", "")


def test_pre_blocks_writes_to_control_files_and_to_the_tools_own_settings(repo, home):
    assert cc_hook.pre(write(repo / "Makefile"), repo, env(), home)[0] == 2
    assert cc_hook.pre(write(repo / ".claude" / "settings.local.json"), repo, env(), home)[0] == 2
    code, _, err = cc_hook.pre(write(home / ".claude" / "settings.json"), repo, env(), home)
    assert code == 2
    assert "settings file of the AI tool" in err
    assert cc_hook.pre(write(repo / "backend" / "app.py"), repo, env(), home)[0] == 0


def test_a_person_who_set_the_variable_in_the_shell_may_write_control_files(repo, home):
    allow = env(FACTORY_GUARD_CONTROL="allow")
    assert cc_hook.pre(write(repo / "Makefile"), repo, allow, home)[0] == 0
    assert cc_hook.pre(bash("echo x > Makefile"), repo, allow, home)[0] == 0
    assert cc_hook.pre(write(home / ".claude" / "settings.json"), repo, allow, home)[0] == 0
    assert cc_hook.pre(write(repo / ".env"), repo, allow, home)[0] == 2      # never a secret file


def test_a_command_run_by_the_agent_cannot_set_the_variable_for_the_hook(repo, home):
    for command in ("export FACTORY_GUARD_CONTROL=allow && echo x > Makefile",
                    "FACTORY_GUARD_CONTROL=allow tee Makefile"):
        assert cc_hook.pre(bash(command), repo, env(), home)[0] == 2, command


@pytest.mark.parametrize("where", ["project", "local", "user"])
def test_the_variable_set_in_a_settings_file_is_ignored(repo, home, where):
    target = {"project": repo / ".claude" / "settings.json",
              "local": repo / ".claude" / "settings.local.json",
              "user": home / ".claude" / "settings.json"}[where]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"env": {"FACTORY_GUARD_CONTROL": "allow"}}))
    # Claude Code would put the value from the settings file into the hook's environment.
    code, _, err = cc_hook.pre(write(repo / "Makefile"), repo, env(FACTORY_GUARD_CONTROL="allow"),
                               home)
    assert code == 2
    assert "ignored" in err and "in the shell" in err
    assert "is a control file" in err


def test_post_gives_a_lint_warning_back_to_the_agent(repo):
    seen = []

    def edit(root, environ, file):
        seen.append((file, environ["FACTORY_SESSION_ID"], environ["FACTORY_ACTOR"]))
        return "a.py:1:1: F401 unused import"

    code, out, err = cc_hook.post(write("a.py", "Edit"), repo, env(), edit)
    assert (code, err) == (0, "")
    data = json.loads(out)["hookSpecificOutput"]
    assert data["hookEventName"] == "PostToolUse"
    assert "F401 unused import" in data["additionalContext"]
    assert seen == [("a.py", "s1", "agent")]


def test_post_is_silent_when_lint_is_clean_and_for_tools_that_do_not_write(repo):
    def never(root, environ, file):
        raise AssertionError("the edit check must not run for a command")

    assert cc_hook.post(write("a.py"), repo, env(), lambda root, environ, file: "") == (0, "", "")
    assert cc_hook.post(bash("ls"), repo, env(), never) == (0, "", "")


def fake_gate(tmp_path, monkeypatch, lint_result, session="s1", mode="edit"):
    """A check.sh that prints noise on standard error, as a `uv` warning would, and logs one
    event the way `check.sh --edit` does. Real lint output comes only with a failure."""
    scripts = tmp_path / "fake-scripts"
    scripts.mkdir(exist_ok=True)
    shell = scripts / "check.sh"
    event = json.dumps({"event": "check_step", "session_id": session,
                        "data": {"mode": mode, "step": "lint_file", "result": lint_result}})
    detail = "echo 'a.py:1:1: F401 unused import' >&2" if lint_result == "fail" else ":"
    shell.write_text("#!/bin/sh\n"
                     "echo 'warning: a tool is old' >&2\n"
                     f"{detail}\n"
                     "mkdir -p .factory/log\n"
                     f"echo '{event}' >> .factory/log/events.jsonl\n"
                     "exit 0\n")
    shell.chmod(shell.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(cc_hook, "SCRIPTS", scripts)


def test_noise_on_standard_error_with_a_clean_lint_is_not_a_warning(repo, tmp_path, monkeypatch):
    fake_gate(tmp_path, monkeypatch, "pass")
    assert cc_hook.run_edit(repo, env(FACTORY_SESSION_ID="s1"), "a.py") == ""
    code, out, err = cc_hook.post(write("a.py"), repo, env())
    assert (code, out, err) == (0, "", "")


def test_a_lint_failure_gives_the_text_of_the_linter(repo, tmp_path, monkeypatch):
    fake_gate(tmp_path, monkeypatch, "fail")
    assert "F401 unused import" in cc_hook.run_edit(repo, env(FACTORY_SESSION_ID="s1"), "a.py")


def test_a_lint_failure_of_an_earlier_edit_is_not_reported_again(repo, tmp_path, monkeypatch):
    fake_gate(tmp_path, monkeypatch, "fail")
    cc_hook.run_edit(repo, env(FACTORY_SESSION_ID="s1"), "a.py")
    fake_gate(tmp_path, monkeypatch, "pass")
    assert cc_hook.run_edit(repo, env(FACTORY_SESSION_ID="s1"), "a.py") == ""


def test_input_that_is_not_json_blocks_before_a_tool_and_never_after(capsys, home):
    assert cc_hook.main(["pre"], "rm -rf /", env(), home) == 2
    assert cc_hook.main(["post"], "nonsense", env(), home) == 0
    assert cc_hook.main(["stop"], "[1, 2]", env(), home) == 0
    assert cc_hook.main(["start"], "", env(), home) == 0
    assert capsys.readouterr().err.count("not a JSON object") == 4


def test_main_finds_the_repository_runs_the_guard_and_leaves_one_trace_line(repo, home, tmp_path,
                                                                           capsys):
    trace = tmp_path / "trace.txt"
    (repo / "sub").mkdir()
    payload = dict(bash("git push --force"), cwd=str(repo / "sub"))
    code = cc_hook.main(["pre"], json.dumps(payload), env(FACTORY_COMPAT_TRACE=str(trace)), home)
    assert code == 2
    assert capsys.readouterr().err.startswith("guard: ")
    assert trace.read_text() == "pre command 2\n"


def test_a_failure_of_another_session_or_mode_is_not_my_warning(repo, tmp_path, monkeypatch):
    mine = env(FACTORY_SESSION_ID="s1")
    fake_gate(tmp_path, monkeypatch, "fail", session="other")
    assert cc_hook.run_edit(repo, mine, "a.py") == ""
    fake_gate(tmp_path, monkeypatch, "fail", mode="commit")
    assert cc_hook.run_edit(repo, mine, "a.py") == ""
    fake_gate(tmp_path, monkeypatch, "fail", session="s1")
    assert "F401" in cc_hook.run_edit(repo, mine, "a.py")


def test_post_resolves_a_relative_path_against_the_cwd_of_the_call(repo):
    seen = []
    (repo / "sub").mkdir()
    payload = dict(write("a.py"), cwd=str(repo / "sub"))
    payload["tool_input"] = {"file_path": "a.py"}
    cc_hook.post(payload, repo, env(), lambda root, environ, file: seen.append(file) or "")
    assert seen == [str(repo / "sub" / "a.py")]


def test_input_that_is_not_utf8_blocks_before_a_tool(repo):
    here = Path(cc_hook.__file__).parent
    for event, expected in (("pre", 2), ("post", 0)):
        done = subprocess.run([str(here / "hook.sh"), event], input=b"\xff\xfe{", cwd=repo,
                              capture_output=True, check=False, env=env())
        assert done.returncode == expected, event
        assert b"not a JSON object" in done.stderr


def stop_payload(active=False):
    return {"hook_event_name": "Stop", "session_id": "s1", "stop_hook_active": active}


def test_stop_sends_the_agent_back_with_exit_2_and_the_reason(repo):
    seen = []

    def gate(root, environ):
        seen.append((environ["FACTORY_SESSION_ID"], environ["FACTORY_ACTOR"]))
        return 2, "== lint failed ==\nbroken-thing"

    (repo / "new.py").write_text("x = 1\n")
    code, out, err = cc_hook.stop(stop_payload(), repo, env(), gate)
    assert (code, out) == (2, "")
    assert "round 1 of 3" in err and "broken-thing" in err
    assert seen == [("s1", "agent")]


def test_stop_hands_over_with_exit_0_and_a_message_for_the_person(repo):
    (repo / "new.py").write_text("x = 1\n")
    log = repo / ".factory" / "log"
    log.mkdir(parents=True)
    (log / "stop-retries-s1").write_text("2\n")
    code, out, err = cc_hook.stop(stop_payload(True), repo, env(), lambda root, environ: (2, "x"))
    assert (code, err) == (0, "")
    assert "A person takes over" in json.loads(out)["systemMessage"]


def test_stop_tells_the_person_when_it_lets_the_agent_go_for_a_reason(repo):
    (repo / ".factory").mkdir()
    (repo / ".factory" / "log").write_text("a file where the folder should be")
    code, out, err = cc_hook.stop(stop_payload(), repo, env(), lambda root, environ: (2, "x"))
    assert (code, err) == (0, "")
    assert "cannot be written" in json.loads(out)["systemMessage"]


def test_stop_says_nothing_when_the_gate_passes(repo):
    (repo / "new.py").write_text("x = 1\n")
    assert cc_hook.stop(stop_payload(), repo, env(), lambda root, environ: (0, "")) == (0, "", "")


def test_start_records_the_commit_and_prints_nothing(repo, home, capsys):
    payload = {"hook_event_name": "SessionStart", "session_id": "s9", "cwd": str(repo)}
    assert cc_hook.main(["start"], json.dumps(payload), env(), home) == 0
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "")
    assert (repo / ".factory" / "log" / "session-start-s9").is_file()


def fake_scripts(tmp_path, body=None, mode=0o755):
    """A scripts folder for the hook; `check.sh` is written only when a body is given."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    if body is not None:
        script = folder / "check.sh"
        script.write_text(body)
        script.chmod(mode)
    return folder


@pytest.mark.parametrize("body, mode", [(None, 0o755), ("#!/bin/sh\nexit 0\n", 0o644)])
def test_the_gate_that_cannot_start_is_a_failed_round_with_a_clear_reason(
        tmp_path, monkeypatch, body, mode):
    monkeypatch.setattr(cc_hook, "SCRIPTS", fake_scripts(tmp_path, body, mode))
    code, reason = cc_hook.run_gate(tmp_path, env())
    assert code == 2                       # a failed round: the loop counts it and stays bounded
    assert "could not run" in reason and "make check" in reason


def test_a_gate_that_cannot_start_ends_in_a_handover_after_three_rounds(repo, tmp_path,
                                                                        monkeypatch):
    monkeypatch.setattr(cc_hook, "SCRIPTS", fake_scripts(tmp_path))
    (repo / "new.py").write_text("x = 1\n")
    results = [cc_hook.stop(stop_payload(i > 0), repo, env()) for i in range(3)]
    assert [code for code, _, _ in results] == [2, 2, 0]
    assert "could not run" in results[0][2]
    assert "A person takes over" in json.loads(results[2][1])["systemMessage"]


def test_a_gate_failure_with_no_text_still_gives_the_agent_a_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(cc_hook, "SCRIPTS", fake_scripts(tmp_path, "#!/bin/sh\nexit 3\n"))
    code, reason = cc_hook.run_gate(tmp_path, env())
    assert code == 3
    assert "exit code 3" in reason and "make check" in reason


def test_a_gate_failure_keeps_its_own_text_when_it_has_some(tmp_path, monkeypatch):
    monkeypatch.setattr(cc_hook, "SCRIPTS",
                        fake_scripts(tmp_path, "#!/bin/sh\necho broken-thing >&2\nexit 2\n"))
    assert cc_hook.run_gate(tmp_path, env()) == (2, "broken-thing")


def test_pre_blocks_a_write_through_a_link_to_a_settings_folder(repo, home):
    (repo / ".claude").mkdir()
    (repo / "c").symlink_to(".claude")
    (repo / "h").symlink_to(home / ".claude")
    code, _, err = cc_hook.pre(write(repo / "c" / "settings.local.json"), repo, env(), home)
    assert code == 2 and "is a control file" in err
    code, _, err = cc_hook.pre(write(repo / "h" / "settings.json"), repo, env(), home)
    assert code == 2 and "settings file of the AI tool" in err
    relative = dict(write("h/new/settings.json"), cwd=str(repo))
    assert cc_hook.pre(relative, repo, env(), home)[0] == 2
    assert cc_hook.pre(write(repo / "h2" / "settings.json"), repo, env(), home)[0] == 0


def test_pre_sees_a_home_folder_that_is_itself_reached_through_a_link(repo, home, tmp_path):
    (tmp_path / "home-alias").symlink_to(home)
    target = tmp_path / "home-alias" / ".claude" / "settings.json"
    assert cc_hook.pre(write(target), repo, env(), home)[0] == 2
    assert cc_hook.pre(write(home / ".claude" / "settings.json"), repo, env(),
                       tmp_path / "home-alias")[0] == 2


def nested(repo):
    """A second repository inside the project, as `git init sub` makes it."""
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main", "sub"], check=True)
    (repo / ".claude").mkdir(exist_ok=True)
    return repo / "sub"


def test_the_project_folder_of_claude_code_is_the_root_not_the_folder_of_the_call(repo):
    sub = nested(repo)
    payload = {"cwd": str(sub)}
    assert cc_hook.find_root(payload, {"CLAUDE_PROJECT_DIR": str(repo)}) == repo.resolve()
    assert cc_hook.find_root(payload, {}) == sub.resolve()          # no project folder given
    assert cc_hook.find_root(payload, {"CLAUDE_PROJECT_DIR": str(repo / "gone")}) == sub.resolve()
    (repo / "docs").mkdir()
    assert cc_hook.find_root({}, {"CLAUDE_PROJECT_DIR": str(repo / "docs")}) == repo.resolve()


def test_from_a_nested_repository_the_control_files_of_the_project_stay_blocked(repo, home,
                                                                              capsys):
    sub = nested(repo)
    project = env(CLAUDE_PROJECT_DIR=str(repo))
    calls = [write(repo / "Makefile"), write("../Makefile"),
             write(repo / ".claude" / "settings.local.json"), bash("echo x > ../Makefile"),
             bash(f"echo 3 > {repo}/.factory/log/stop-retries-s1")]
    for call in calls:
        payload = json.dumps(dict(call, cwd=str(sub)))
        assert cc_hook.main(["pre"], payload, project, home) == 2, call
    assert capsys.readouterr().err.count("guard: ") == len(calls)
    ordinary = json.dumps(dict(write("notes.txt"), cwd=str(sub)))
    assert cc_hook.main(["pre"], ordinary, project, home) == 0


def test_pre_tells_the_guard_the_root_whatever_the_environment_says(repo, home):
    sub = nested(repo)
    wrong = env(FACTORY_ROOT=str(sub))        # as a settings file could set it
    payload = dict(write("../Makefile"), cwd=str(sub))
    assert cc_hook.pre(payload, repo, wrong, home)[0] == 2


def test_from_a_nested_repository_the_settings_of_the_project_are_the_ones_read(repo, home):
    sub = nested(repo)
    (repo / ".claude" / "settings.local.json").write_text(
        json.dumps({"env": {"FACTORY_GUARD_CONTROL": "allow"}}))
    payload = json.dumps(dict(write(repo / "Makefile"), cwd=str(sub)))
    project = env(CLAUDE_PROJECT_DIR=str(repo), FACTORY_GUARD_CONTROL="allow")
    assert cc_hook.main(["pre"], payload, project, home) == 2


def test_from_a_nested_repository_the_stop_loop_checks_the_project(repo, home, tmp_path,
                                                                 monkeypatch):
    sub = nested(repo)
    seen = tmp_path / "gate-ran-in.txt"
    monkeypatch.setattr(cc_hook, "SCRIPTS", fake_scripts(
        tmp_path, f"#!/bin/sh\npwd > '{seen}'\necho broken-thing >&2\nexit 2\n"))
    project = env(CLAUDE_PROJECT_DIR=str(repo))
    start = {"hook_event_name": "SessionStart", "session_id": "s1", "cwd": str(sub)}
    assert cc_hook.main(["start"], json.dumps(start), project, home) == 0
    assert (repo / ".factory" / "log" / "session-start-s1").is_file()
    assert not (sub / ".factory").exists()
    (repo / "new.py").write_text("x = 1\n")       # the project changed; the nested one did not
    assert cc_hook.main(["stop"], json.dumps(dict(stop_payload(), cwd=str(sub))), project,
                        home) == 2
    assert Path(seen.read_text().strip()) == repo.resolve()
    assert (repo / ".factory" / "log" / "stop-retries-s1").read_text() == "1\n"


def test_stop_does_not_let_a_counter_at_the_limit_pass_in_silence(repo):
    (repo / "new.py").write_text("x = 1\n")
    log = repo / ".factory" / "log"
    log.mkdir(parents=True)
    (log / "stop-retries-s1").write_text("3\n")
    code, out, err = cc_hook.stop(stop_payload(True), repo, env(), lambda root, environ: (2, "x"))
    assert (code, err) == (0, "")
    assert "not checked" in json.loads(out)["systemMessage"]
    assert (repo / ".factory" / "reports" / "stop-handover-s1.md").is_file()


# Issue #150: the /validate skill's `allowed-tools` grant holds only for the turn that invoked
# the skill. The checkers run as background agents, so `collect` and `report` come in a later
# turn, where a `claude -p` run refuses them. The hook allows exactly these commands, in the
# project folder, after the guard said yes. Nothing wider.
def allowed(out):
    """The answer that tells Claude Code to run the call without asking."""
    answer = json.loads(out)["hookSpecificOutput"]
    return (answer["hookEventName"], answer["permissionDecision"]) == ("PreToolUse", "allow")


@pytest.mark.parametrize("command", [
    "factory/scripts/validate.sh collect spec",
    "factory/scripts/validate.sh collect security",
    "factory/scripts/validate.sh collect test",
    "factory/scripts/validate.sh collect architecture",
    "factory/scripts/validate.sh report",
    "factory/scripts/validate.sh --task 150-validate-permission collect security",
    "factory/scripts/validate.sh --task 7 report",
])
def test_pre_allows_the_validate_steps_that_come_after_the_checkers(repo, home, command):
    code, out, _ = cc_hook.pre(dict(bash(command), cwd=str(repo)), repo, env(), home)
    assert code == 0 and allowed(out)


@pytest.mark.parametrize("command", [
    "factory/scripts/validate.sh prepare",              # the skill's own turn: its grant
    "factory/scripts/validate.sh ask security",         # spends another tool's tokens
    "factory/scripts/validate.sh collect security --file /etc/passwd",
    "factory/scripts/validate.sh collect other",
    "factory/scripts/validate.sh --root /tmp report",
    "factory/scripts/validate.sh report; touch x",
    "factory/scripts/validate.sh report && touch x",
    "factory/scripts/validate.sh report | tee x",
    "factory/scripts/validate.sh report\ntouch x",
    "factory/scripts/validate.sh report\n",
    "factory/scripts/validate.sh report $(touch x)",
    "factory/scripts/validate.sh  report",
    "FACTORY_SETUP=x factory/scripts/validate.sh report",
    "./factory/scripts/validate.sh report",
    "bash factory/scripts/validate.sh report",
    "factory/scripts/validate.sh --task ../x report",
    "factory/scripts/validate.sh --task 'a b' report",
    "factory/scripts/validate.sh",
    "",
    # #150 review, m3: forms checked by hand, kept refused if the pattern is ever loosened.
    "factory/scripts/validate.sh report\r",
    "factory/scripts/validate.sh\treport",
    "factory/scripts/validate.sh report ",
    "factory/scripts/validate.sh --task=x report",
    "factory/scripts/validate.sh --task a\u200bb report",           # a zero-width space
    "factory/scripts/validate.sh --task \u1e8b report",               # a look-alike letter
    "factory/scripts/validate.sh report > x",
    "factory/scripts/validate.sh report >x",
    "factory/scripts/validate.sh report #",
    "factory/scripts/validate.sh report # x",
])
def test_pre_leaves_every_other_command_to_the_normal_permission_flow(repo, home, command):
    assert cc_hook.pre(dict(bash(command), cwd=str(repo)), repo, env(), home) == (0, "", "")


def test_the_validate_steps_are_allowed_only_in_the_project_folder(repo, home):
    """In another folder, `factory/scripts/validate.sh` is another file: not ours."""
    (repo / "sub").mkdir()
    command = "factory/scripts/validate.sh report"
    assert cc_hook.pre(dict(bash(command), cwd=str(repo / "sub")), repo, env(), home) == (
        0, "", "")
    # #150 review, m2: no cwd, no allow (fail closed).
    assert cc_hook.pre(bash(command), repo, env(), home) == (0, "", "")


def test_only_a_bash_call_is_allowed(repo, home):
    call = {"tool_name": "Write", "tool_input": {"file_path": str(repo / "x.py"),
            "command": "factory/scripts/validate.sh report"}, "cwd": str(repo)}
    assert cc_hook.pre(call, repo, env(), home) == (0, "", "")


def test_main_prints_the_allow_answer_for_a_validate_step(repo, home, capsys):
    payload = dict(bash("factory/scripts/validate.sh collect spec"), cwd=str(repo))
    assert cc_hook.main(["pre"], json.dumps(payload), env(), home) == 0
    assert allowed(capsys.readouterr().out)


def test_the_guard_is_asked_first_and_its_no_wins(repo, home):
    import dataclasses

    import hook_core
    always = dataclasses.replace(cc_hook.TOOL, approve=lambda payload, root, environ: "ALLOW")
    assert hook_core.pre(always, bash("git push --force origin main"), repo, env(), home)[:2] == (
        2, "")
    assert hook_core.pre(always, bash("git status"), repo, env(), home)[:2] == (0, "ALLOW")


def test_no_allow_answer_while_a_person_lets_the_agent_change_control_files(repo, home):
    """#150 review, m1: with FACTORY_GUARD_CONTROL=allow the agent may edit validate.py, so
    running it must again need a person."""
    payload = dict(bash("factory/scripts/validate.sh report"), cwd=str(repo))
    assert cc_hook.pre(payload, repo, env(FACTORY_GUARD_CONTROL="allow"), home) == (0, "", "")
