import json
import os

import cx_hook
import pytest

import patch_hook


def test_the_shell_tool_becomes_a_command():
    payload = {"tool_name": "Bash", "tool_input": {"command": "git status"}, "session_id": "s"}
    assert cx_hook.guard_input(payload) == {"tool": "command", "command": "git status"}


@pytest.mark.parametrize("tool", ["Write", "collaborationspawn_agent", "tool_of_next_year"])
def test_an_unknown_tool_is_not_judged(tool):
    assert cx_hook.guard_input({"tool_name": tool, "tool_input": {"x": 1}}) is None


def test_the_project_folder_comes_from_the_generated_command():
    assert cx_hook.TOOL.root_variables == ("FACTORY_PROJECT_DIR",)
    assert cx_hook.TOOL.settings_folder == ".codex"


def test_hook_sh_gives_the_project_folder_to_the_hook(tmp_path):
    import subprocess
    from pathlib import Path
    here = Path(cx_hook.__file__).resolve().parent
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "uv").write_text('#!/bin/sh\nprintf "%s" "$FACTORY_PROJECT_DIR"\n', encoding="utf-8")
    (stub / "uv").chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "PATH": f"{stub}:{os.environ['PATH']}"}
    done = subprocess.run([str(here / "hook.sh"), "pre"], capture_output=True, text=True,
                          env=env, check=True)
    assert done.stdout == str(here.parents[2])


# --- the patch tool (branch E). The patch cases came from the OpenCode tests. ---------------------

PATCH = ("*** Begin Patch\n*** Add File: new.py\n+x = 1\n*** Update File: src/a.py\n"
         "@@\n-a\n+b\n*** Delete File: old.txt\n*** Update File: b.py\n*** Move to: .env\n"
         "*** End Patch")


def test_a_patch_names_every_file_it_touches():
    assert patch_hook.patch_paths(PATCH) == ["new.py", "src/a.py", "old.txt", "b.py", ".env"]
    assert patch_hook.patch_paths("no files here") is None


def test_the_space_after_the_colon_is_optional():
    text = "*** Add File:a.py\n*** Update File:Makefile\n*** Delete File:x\n*** Move to:.env"
    assert patch_hook.patch_paths(text) == ["a.py", "Makefile", "x", ".env"]


def test_windows_line_ends_leave_no_carriage_return_in_a_path():
    assert patch_hook.patch_paths("*** Update File: a.py\r\n*** Move to: .env\r\n") == [
        "a.py", ".env"]
    assert patch_hook.patch_paths("*** Update File:a.py\r\n*** Move to:.env\r\n") == [
        "a.py", ".env"]


@pytest.mark.parametrize("text", [
    "*** Update File:\r\n", "*** Add File: ok.py\r\n*** Update File:\r\n",
    "*** Add File: ok.py\n*** Update File:\n", "*** Add File: ok.py\n*** Move to :  \n",
    "*** Add File: ok.py\n*** Delete File\n"])
def test_a_header_without_a_path_blocks_the_whole_patch(text):
    assert patch_hook.patch_paths(text) is None


def run(repo, tmp_path, trace, patch):
    env = {key: value for key, value in os.environ.items() if key != "FACTORY_GUARD_CONTROL"}
    env.update(FACTORY_PROJECT_DIR=str(repo), FACTORY_COMPAT_TRACE=str(trace))
    payload = {"tool_name": "apply_patch", "tool_input": {"command": patch},
               "session_id": "s", "cwd": str(repo), "hook_event_name": "PreToolUse"}
    return cx_hook.main(["pre"], json.dumps(payload), env, tmp_path / "home")


def test_codex_patch_tool_is_guarded(repo, tmp_path):
    # Codex 0.163.0 gives the patch text in tool_input.command (probe (c)).
    assert cx_hook.guard_input({"tool_name": "apply_patch", "tool_input": {"command": PATCH}}) \
        == {"tool": "write", "path": "new.py"}
    trace = tmp_path / "trace.txt"
    patch = "*** Begin Patch\n*** Add File: ok.py\n+x\n*** Update File: Makefile\n@@\n-a\n+b"
    assert run(repo, tmp_path, trace, patch) == 2
    assert trace.read_text(encoding="utf-8").split("\n")[:2] == ["pre write 0", "pre write 2"]
    absolute = f"*** Begin Patch\n*** Add File: {repo / '.github' / 'x.yml'}\n+x"
    assert run(repo, tmp_path, tmp_path / "t", absolute) == 2
    assert run(repo, tmp_path, tmp_path / "t", "*** Begin Patch\n*** Add File: a.py\n+x") == 0
    assert run(repo, tmp_path, tmp_path / "t", "*** Add File: ok.py\n*** Move to:Makefile") == 2


def test_a_codex_patch_with_no_readable_file_is_blocked(repo, tmp_path, capsys):
    assert run(repo, tmp_path, tmp_path / "t", "nonsense") == 2
    assert "names no file" in capsys.readouterr().err
