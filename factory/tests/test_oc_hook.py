import json
import os

import oc_hook
import pytest


def call(tool, **args):
    return {"tool_name": tool, "tool_input": args, "session_id": "ses_1"}


def test_the_shell_tool_becomes_a_command():
    assert oc_hook.guard_input(call("bash", command="git status")) == {
        "tool": "command", "command": "git status"}


@pytest.mark.parametrize("tool", ["write", "edit"])
def test_a_file_tool_becomes_a_write(tool):
    assert oc_hook.guard_input(call(tool, filePath="a.py")) == {"tool": "write", "path": "a.py"}


def test_the_read_tool_becomes_a_read():
    assert oc_hook.guard_input(call("read", filePath=".env")) == {"tool": "read", "path": ".env"}


@pytest.mark.parametrize("tool", ["glob", "task", "webfetch", "websearch", "todowrite", "skill",
                                  "question", "tool_of_next_year"])     # #344: grep is judged
def test_an_unknown_tool_is_not_judged(tool):
    assert oc_hook.guard_input(call(tool, pattern="x")) is None


def test_the_project_folder_comes_from_the_plugin():
    assert oc_hook.TOOL.root_variables == ("FACTORY_PROJECT_DIR",)


PATCH = ("*** Begin Patch\n*** Add File: new.py\n+x = 1\n*** Update File: src/a.py\n"
         "@@\n-a\n+b\n*** Delete File: old.txt\n*** Update File: b.py\n*** Move to: .env\n"
         "*** End Patch")


def test_the_patch_cases_live_in_the_hook_core():
    # The cases of patch_paths moved to test_cx_hook.py with the function (plan 7b, Task 2).
    assert not hasattr(oc_hook, "patch_paths")


def test_the_patch_tool_is_judged_as_a_write():
    assert oc_hook.guard_input(call("apply_patch", patchText=PATCH)) == {
        "tool": "write", "path": "new.py"}


def run(repo, tmp_path, trace, patch):
    env = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env.update(FACTORY_PROJECT_DIR=str(repo), FACTORY_COMPAT_TRACE=str(trace))
    payload = {"tool_name": "apply_patch", "tool_input": {"patchText": patch},
               "session_id": "s", "cwd": str(repo)}
    return oc_hook.main(["pre"], json.dumps(payload), env, tmp_path / "home")


def test_a_patch_with_a_control_file_is_blocked(repo, tmp_path):
    trace = tmp_path / "trace.txt"
    patch = "*** Begin Patch\n*** Add File: ok.py\n+x\n*** Update File: Makefile\n@@\n-a\n+b"
    assert run(repo, tmp_path, trace, patch) == 2
    assert trace.read_text(encoding="utf-8").split("\n")[:2] == ["pre write 0", "pre write 2"]


def test_a_patch_with_no_readable_file_is_blocked(repo, tmp_path, capsys):
    assert run(repo, tmp_path, tmp_path / "t", "nonsense") == 2
    assert "names no file" in capsys.readouterr().err


def test_a_patch_of_clean_files_goes_through(repo, tmp_path):
    assert run(repo, tmp_path, tmp_path / "t", "*** Begin Patch\n*** Add File: a.py\n+x") == 0


def test_a_no_space_header_after_a_clean_file_is_blocked(repo, tmp_path):
    patch = "*** Begin Patch\n*** Add File: ok.py\n+x\n*** Update File:Makefile\n@@\n-a\n+b"
    assert run(repo, tmp_path, tmp_path / "t", patch) == 2
    assert run(repo, tmp_path, tmp_path / "t", "*** Add File: ok.py\n*** Move to:Makefile") == 2


def test_a_move_to_a_control_file_with_windows_line_ends_is_blocked(repo, tmp_path):
    patch = "*** Update File: a.py\r\n*** Move to:Makefile\r\n"
    assert run(repo, tmp_path, tmp_path / "t", patch) == 2
    assert run(repo, tmp_path, tmp_path / "t", "*** Move to:.env\r\n") == 2


def run_command(repo, tmp_path, command, **more):
    env = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env["FACTORY_PROJECT_DIR"] = str(repo)
    payload = {"tool_name": "bash", "tool_input": {"command": command, **more},
               "session_id": "s", "cwd": str(repo)}
    return oc_hook.main(["pre"], json.dumps(payload), env, tmp_path / "home")


def test_the_folder_of_a_command_goes_to_the_hook_core_and_only_when_given():
    assert oc_hook.guard_input(call("bash", command="ls", workdir="docs")) == {
        "tool": "command", "command": "ls", "cwd": "docs"}
    for nothing in ("", None, 7):
        assert oc_hook.guard_input(call("bash", command="ls", workdir=nothing)) == {
            "tool": "command", "command": "ls"}


def test_a_command_in_a_control_folder_is_judged_there(repo, tmp_path):
    (repo / "factory").mkdir()
    (repo / "docs").mkdir()
    assert run_command(repo, tmp_path, "echo x > note.txt") == 0
    assert run_command(repo, tmp_path, "echo x > note.txt", workdir=str(repo / "factory")) == 2
    assert run_command(repo, tmp_path, "echo x > note.txt", workdir="factory") == 2   # relative
    assert run_command(repo, tmp_path, "touch ../Makefile", workdir=str(repo / "docs")) == 2
    (repo / "~").mkdir()                # a folder named `~` is not the home folder
    assert run_command(repo, tmp_path, "touch ../Makefile", workdir="~") == 2
    assert run_command(repo, tmp_path, "touch ../notes.txt", workdir="docs") == 0


def test_a_command_in_a_folder_outside_the_repository_is_still_judged(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assert run_command(repo, tmp_path, "touch Makefile", workdir=str(outside)) == 0
    assert run_command(repo, tmp_path, f"touch {repo}/Makefile", workdir=str(outside)) == 2
    assert run_command(repo, tmp_path, "touch ../repo/Makefile", workdir=str(outside)) == 2


@pytest.mark.parametrize("more", [{}, {"workdir": ""}, {"workdir": None}])
def test_without_a_folder_a_command_is_judged_as_before(repo, tmp_path, more):
    assert run_command(repo, tmp_path, "touch Makefile", **more) == 2
    assert run_command(repo, tmp_path, "touch notes.txt", **more) == 0
