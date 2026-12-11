import json
import os

import pytest

import hook_core


def guard_input(payload):
    data = payload.get("tool_input") or {}
    if payload.get("tool_name") == "shell":
        found = {"tool": "command", "command": data.get("cmd", "")}
        if data.get("dir"):
            found["cwd"] = data["dir"]
        return found
    if payload.get("tool_name") == "put":
        return {"tool": "write", "path": data.get("where", "")}
    return None


TOOL = hook_core.Tool(name="Other Tool", guard_input=guard_input,
                      root_variables=("FIRST_DIR", "SECOND_DIR"), settings_folder=".other",
                      project_settings=("settings.json",), home_settings=("settings.json",))


def env(**extra):
    base = {key: value for key, value in os.environ.items() if key != hook_core.CONTROL}
    base.update(extra)
    return base


def put(path):
    return {"tool_name": "put", "tool_input": {"where": str(path)}, "session_id": "s1"}


def test_the_root_is_the_first_variable_that_names_a_folder(repo, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    found = hook_core.find_root(TOOL, {"cwd": str(other)},
                                {"FIRST_DIR": str(repo), "SECOND_DIR": str(other)})
    assert found == repo.resolve()


def test_the_root_falls_to_the_second_variable(repo):
    found = hook_core.find_root(TOOL, {}, {"FIRST_DIR": "/no/such/folder",
                                           "SECOND_DIR": str(repo)})
    assert found == repo.resolve()


def test_the_root_falls_to_the_folder_of_the_call(repo):
    assert hook_core.find_root(TOOL, {"cwd": str(repo)}, {}) == repo.resolve()


def test_a_write_to_the_tools_folder_in_the_home_is_blocked(repo, tmp_path):
    home = tmp_path / "home"
    (home / ".other").mkdir(parents=True)
    code, _, err = hook_core.pre(TOOL, put(home / ".other" / "settings.json"), repo, env(), home)
    assert code == 2 and "settings file of the AI tool" in err


def test_the_control_variable_set_in_the_tools_settings_is_ignored(repo, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (repo / ".other").mkdir()
    (repo / ".other" / "settings.json").write_text(
        json.dumps({"env": {hook_core.CONTROL: "allow"}}), encoding="utf-8")
    code, _, err = hook_core.pre(TOOL, put(repo / "Makefile"), repo,
                                 env(**{hook_core.CONTROL: "allow"}), home)
    assert code == 2 and "before starting Other Tool" in err


def test_an_unknown_tool_is_not_judged(repo, tmp_path):
    payload = {"tool_name": "new_thing", "tool_input": {"x": 1}}
    assert hook_core.pre(TOOL, payload, repo, env(), tmp_path) == (0, "", "")


@pytest.mark.parametrize("event, code", [("pre", 2), ("stop", 0)])
def test_input_that_is_not_json_blocks_only_before_a_tool_call(event, code, tmp_path):
    trace = tmp_path / "trace.txt"
    done = hook_core.main(TOOL, [event], "not json", env(FACTORY_COMPAT_TRACE=str(trace)),
                          tmp_path)
    assert done == code and trace.read_text(encoding="utf-8") == f"{event} - {code}\n"


def shell(cmd, **more):
    return {"tool_name": "shell", "tool_input": {"cmd": cmd, **more}, "session_id": "s1"}


def fake_guard(tmp_path, monkeypatch, body):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "guard.sh").write_text(body, encoding="utf-8")
    (scripts / "guard.sh").chmod(0o755)
    monkeypatch.setattr(hook_core, "SCRIPTS", scripts)


def recording_guard(tmp_path, monkeypatch):
    """A guard that allows, and writes down what it was given and where it ran."""
    seen = tmp_path / "seen"
    fake_guard(tmp_path, monkeypatch, f'#!/bin/sh\ncat > "{seen}.json"\npwd > "{seen}.cwd"\n'
                                      f'echo "$FACTORY_GUARD_CWD" > "{seen}.named"\n')
    return seen


def ran_in(seen):
    return os.path.realpath(seen.with_name("seen.cwd").read_text(encoding="utf-8").strip())


def test_a_command_is_judged_from_the_folder_the_tool_names(repo, tmp_path, monkeypatch):
    seen = recording_guard(tmp_path, monkeypatch)
    (repo / "sub").mkdir()
    code, _, _ = hook_core.pre(TOOL, shell("ls", dir=str(repo / "sub")), repo, env(), tmp_path)
    assert code == 0 and ran_in(seen) == os.path.realpath(repo / "sub")
    # The guard gets its own two words, and not the folder.
    assert json.loads(seen.with_name("seen.json").read_text(encoding="utf-8")) == {
        "tool": "command", "command": "ls"}


def test_a_relative_folder_is_read_from_the_folder_of_the_call(repo, tmp_path, monkeypatch):
    seen = recording_guard(tmp_path, monkeypatch)
    (repo / "docs" / "deep").mkdir(parents=True)
    payload = dict(shell("ls", dir="deep"), cwd=str(repo / "docs"))
    assert hook_core.pre(TOOL, payload, repo, env(), tmp_path)[0] == 0
    assert ran_in(seen) == os.path.realpath(repo / "docs" / "deep")


def test_a_folder_named_tilde_is_a_folder_of_the_call_not_the_home(repo, tmp_path, monkeypatch):
    # A tool joins `~` to the folder of the call as it is. Reading it as the home folder would
    # judge the command somewhere it does not run.
    seen = recording_guard(tmp_path, monkeypatch)
    home = tmp_path / "home"
    home.mkdir()
    (repo / "~").mkdir()
    assert hook_core.pre(TOOL, shell("ls", dir="~"), repo, env(), home)[0] == 0
    assert ran_in(seen) == os.path.realpath(repo / "~")


@pytest.mark.parametrize("folder", ["", 7, None, "a\0b"])
def test_without_a_folder_name_the_folder_of_the_call_is_used(repo, tmp_path, monkeypatch,
                                                              folder):
    seen = recording_guard(tmp_path, monkeypatch)
    payload = shell("ls")
    payload["tool_input"]["dir"] = folder
    assert hook_core.pre(TOOL, payload, repo, env(), tmp_path)[0] == 0
    assert ran_in(seen) == os.path.realpath(repo)
    assert seen.with_name("seen.named").read_text(encoding="utf-8").strip() == ""


@pytest.mark.parametrize("body", ["#!/bin/sh\nexit 1\n", "#!/bin/sh\nkill -9 $$\n", None])
def test_a_guard_that_crashes_or_cannot_start_blocks(repo, tmp_path, monkeypatch, body):
    if body is None:
        monkeypatch.setattr(hook_core, "SCRIPTS", tmp_path / "nothing-here")
    else:
        fake_guard(tmp_path, monkeypatch, body)
    code, out, err = hook_core.pre(TOOL, shell("ls"), repo, env(), tmp_path)
    assert (code, out) == (2, "")
    assert "could not run" in err and "is blocked" in err


@pytest.mark.parametrize("code, text", [(0, ""), (2, "guard: no.\n")])
def test_the_guards_own_two_answers_are_passed_on(repo, tmp_path, monkeypatch, code, text):
    fake_guard(tmp_path, monkeypatch, f"#!/bin/sh\nprintf '{text.strip()}' >&2\nexit {code}\n")
    done = hook_core.pre(TOOL, shell("ls"), repo, env(), tmp_path)
    assert done[0] == code and "could not run" not in done[2]


def test_an_error_inside_the_hook_blocks_before_a_tool_call(repo, tmp_path, capsys):
    def broken(payload):
        raise KeyError("a shape nobody planned for")

    tool = hook_core.Tool(name="Other Tool", guard_input=broken, root_variables=("FIRST_DIR",),
                          settings_folder=".other")
    trace = tmp_path / "trace.txt"
    done = hook_core.main(tool, ["pre"], "{}", env(FIRST_DIR=str(repo),
                                                   FACTORY_COMPAT_TRACE=str(trace)), tmp_path)
    assert done == 2 and trace.read_text(encoding="utf-8") == "pre - broken\n"
    err = capsys.readouterr().err
    assert "could not run" in err and "KeyError" in err and "nobody planned" not in err


# --- N-2: a guard that could not run has its own word in the trace -------------------------

def traced(tmp_path, payload, repo, tool=TOOL):
    trace = tmp_path / "trace.txt"
    code = hook_core.main(tool, ["pre"], json.dumps(payload),
                          env(FIRST_DIR=str(repo), FACTORY_COMPAT_TRACE=str(trace)), tmp_path)
    return code, trace.read_text(encoding="utf-8")


@pytest.mark.parametrize("body", ["#!/bin/sh\nexit 1\n", "#!/bin/sh\nkill -9 $$\n", None])
def test_a_guard_that_could_not_run_blocks_and_is_traced_as_broken(repo, tmp_path, monkeypatch,
                                                                   body):
    if body is None:
        monkeypatch.setattr(hook_core, "SCRIPTS", tmp_path / "nothing-here")
    else:
        fake_guard(tmp_path, monkeypatch, body)
    assert traced(tmp_path, shell("ls"), repo) == (2, "pre command broken\n")
    assert traced(tmp_path, put("a.txt"), repo)[1].endswith("pre write broken\n")


def test_a_guard_that_said_no_is_still_traced_with_its_code(repo, tmp_path, monkeypatch):
    fake_guard(tmp_path, monkeypatch, "#!/bin/sh\necho 'guard: no.' >&2\nexit 2\n")
    assert traced(tmp_path, shell("ls"), repo) == (2, "pre command 2\n")


def test_a_guard_that_allowed_is_traced_with_0(repo, tmp_path, monkeypatch):
    recording_guard(tmp_path, monkeypatch)
    assert traced(tmp_path, shell("ls"), repo) == (0, "pre command 0\n")


# --- N-7: a named folder that is not there yet -------------------------------------------

def test_a_folder_that_does_not_exist_is_still_the_folder_the_guard_judges_from(
        repo, tmp_path, monkeypatch):
    seen = recording_guard(tmp_path, monkeypatch)
    payload = dict(shell("ls", dir="no/such/folder"), cwd=str(repo))
    assert hook_core.pre(TOOL, payload, repo, env(), tmp_path)[0] == 0
    assert ran_in(seen) == os.path.realpath(repo)            # it cannot run where nothing is
    assert seen.with_name("seen.named").read_text(encoding="utf-8").strip() == str(
        repo / "no" / "such" / "folder")


def test_a_folder_that_exists_needs_no_word_to_the_guard_and_a_shell_value_is_dropped(
        repo, tmp_path, monkeypatch):
    seen = recording_guard(tmp_path, monkeypatch)
    (repo / "sub").mkdir()
    hook_core.pre(TOOL, shell("ls", dir="sub"), repo, env(FACTORY_GUARD_CWD="/elsewhere"),
                  tmp_path)
    assert seen.with_name("seen.named").read_text(encoding="utf-8").strip() == ""
    hook_core.pre(TOOL, shell("ls"), repo, env(FACTORY_GUARD_CWD="/elsewhere"), tmp_path)
    assert seen.with_name("seen.named").read_text(encoding="utf-8").strip() == ""


@pytest.mark.parametrize("folder, command, code", [
    ("factory/new", "touch x", 2),              # the review's probe: it was allowed
    ("new", "touch ../Makefile", 2),
    ("docs/new", "touch x", 0),
    ("docs/new", "touch ../../Makefile", 2),
])
def test_the_real_guard_judges_a_command_from_a_folder_that_is_not_there_yet(
        repo, tmp_path, folder, command, code):
    done = hook_core.pre(TOOL, shell(command, dir=folder), repo, env(), tmp_path)
    assert done[0] == code and "could not run" not in done[2]
    if code == 2:
        assert "control file" in done[2]


# --- parked by the final review of plan 2i, closed in the clean-up (P2-S34) ----------------

@pytest.mark.parametrize("folder, command", [("docs/new", "touch Makefile"),
                                             ("docs/new", "touch factory/tools.yaml")])
def test_a_command_in_a_folder_that_is_not_there_is_also_judged_from_the_folder_of_the_call(
        repo, tmp_path, folder, command):
    # A tool may run the command where the session is when the named folder does not exist.
    done = hook_core.pre(TOOL, shell(command, dir=folder), repo, env(), tmp_path)
    assert done[0] == 2 and "control file" in done[2]


# --- make job: the router runs the check after a local session (P5-S5) -------------------------

def stop_events(repo):
    path = repo / ".factory" / "log" / "events.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [json.loads(line) for line in lines]


def test_the_stop_hook_of_a_make_job_session_skips_the_gate_and_logs_it(repo):
    seen = []
    (repo / "new.py").write_text("x = 1\n")
    result = hook_core.stop({"session_id": "s1"}, repo,
                            env(**{hook_core.JOB_CHECKS: "router"}),
                            lambda root, environ: seen.append(1) or (2, "x"))
    assert result == (0, "", "") and seen == []
    [line] = stop_events(repo)
    assert line["event"] == "check_step" and line["data"]["result"] == "skipped"
    assert "make job runs the check after the session" in line["reason"]
    assert line["session_id"] == "s1"


@pytest.mark.parametrize("value", [None, "Router", "yes", "router "])
def test_without_exactly_router_the_stop_hook_runs_the_gate_as_before(repo, value):
    seen = []
    (repo / "new.py").write_text("x = 1\n")
    extra = {} if value is None else {hook_core.JOB_CHECKS: value}
    code, _, err = hook_core.stop({"session_id": "s1"}, repo, env(**extra),
                                  lambda root, environ: seen.append(1) or (2, "broken-thing"))
    assert seen == [1] and code == 2 and "broken-thing" in err
    assert all(line["data"].get("result") != "skipped" for line in stop_events(repo))
