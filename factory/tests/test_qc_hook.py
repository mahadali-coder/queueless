import json
import os

import pytest
import qc_hook


def call(tool, **data):
    return {"tool_name": tool, "tool_input": data, "session_id": "s1"}


def test_the_shell_tool_becomes_a_command():
    assert qc_hook.guard_input(call("run_shell_command", command="git status")) == {
        "tool": "command", "command": "git status"}


@pytest.mark.parametrize("tool", ["write_file", "edit"])
def test_a_file_tool_becomes_a_write(tool):
    assert qc_hook.guard_input(call(tool, file_path="a.py", content="x")) == {
        "tool": "write", "path": "a.py"}


def test_the_read_tool_becomes_a_read():
    assert qc_hook.guard_input(call("read_file", file_path=".env")) == {
        "tool": "read", "path": ".env"}


@pytest.mark.parametrize("tool", ["glob", "agent", "tool_of_next_year"])   # #344: glob lists
def test_an_unknown_tool_is_not_judged(tool):
    assert qc_hook.guard_input(call(tool, pattern="x")) is None


def test_the_tools_own_variable_comes_first():
    assert qc_hook.TOOL.root_variables == ("QWEN_PROJECT_DIR", "CLAUDE_PROJECT_DIR")
    assert qc_hook.TOOL.settings_folder == ".qwen"


def test_a_write_to_a_control_file_is_blocked_for_real(repo, tmp_path):
    env = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env["QWEN_PROJECT_DIR"] = str(repo)
    payload = '{"tool_name": "write_file", "tool_input": {"file_path": "Makefile"}, "cwd": "%s"}'
    code = qc_hook.main(["pre"], payload % repo, env, tmp_path)
    assert code == 2


def run_command(repo, tmp_path, command, **more):
    env = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env["QWEN_PROJECT_DIR"] = str(repo)
    payload = {"tool_name": "run_shell_command", "tool_input": {"command": command, **more},
               "session_id": "s", "cwd": str(repo)}
    return qc_hook.main(["pre"], json.dumps(payload), env, tmp_path / "home")


def test_the_folder_of_a_command_goes_to_the_hook_core_and_only_when_given():
    assert qc_hook.guard_input(call("run_shell_command", command="ls", directory="docs")) == {
        "tool": "command", "command": "ls", "cwd": "docs"}
    for nothing in ("", None, 7):
        assert qc_hook.guard_input(call("run_shell_command", command="ls", directory=nothing)) == {
            "tool": "command", "command": "ls"}


def test_a_command_in_a_control_folder_is_judged_there(repo, tmp_path):
    (repo / "factory").mkdir()
    (repo / "docs").mkdir()
    assert run_command(repo, tmp_path, "echo x > note.txt") == 0
    assert run_command(repo, tmp_path, "echo x > note.txt", directory=str(repo / "factory")) == 2
    assert run_command(repo, tmp_path, "echo x > note.txt", directory="factory") == 2   # relative
    assert run_command(repo, tmp_path, "touch ../Makefile", directory=str(repo / "docs")) == 2
    assert run_command(repo, tmp_path, "touch ../notes.txt", directory="docs") == 0


def test_a_command_in_a_folder_outside_the_repository_is_still_judged(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assert run_command(repo, tmp_path, "touch Makefile", directory=str(outside)) == 0
    assert run_command(repo, tmp_path, f"touch {repo}/Makefile", directory=str(outside)) == 2
    assert run_command(repo, tmp_path, "touch ../repo/Makefile", directory=str(outside)) == 2


@pytest.mark.parametrize("more", [{}, {"directory": ""}, {"directory": None}])
def test_without_a_folder_a_command_is_judged_as_before(repo, tmp_path, more):
    assert run_command(repo, tmp_path, "touch Makefile", **more) == 2
    assert run_command(repo, tmp_path, "touch notes.txt", **more) == 0
