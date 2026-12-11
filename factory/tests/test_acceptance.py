"""make acceptance TOOL=<setup>: the five-point check of an AI tool (plan 7b, Task 4).

No AI tool starts here. The driver and the sessions are stand-ins; the install, the sample's
`make check` and its commit hook are real, so the full run takes a while and is done once.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import acceptance
import acceptance_outside
import compat_core
import setups
from install_helpers import ROOT, git, newer_starter, snapshot

VERSION = (ROOT / "factory/VERSION").read_text(encoding="utf-8").strip()
SETUP = setups.load(ROOT)["claude-code"]
CHECKERS = {"spec": True, "test": True, "architecture": True}


def driver(**more) -> compat_core.Driver:
    values = {"key": "claude-code", "label": "Stand-in", "binary": "stand-in-tool",
              "command": lambda prompt: ["true"], "environment": lambda env, trace, work: dict(env),
              "version_label": lambda output: "Stand-in 1.0", "validate_prompt": "/validate"}
    values.update(more)
    return compat_core.Driver(**values)


def write_report(sample: Path, valid: dict[str, bool] | None = None,
                 asked: dict[str, str] | None = None, rows: tuple[str, ...] | None = None) -> None:
    """What one /validate run leaves: input.json, a result per checker, the report."""
    valid = CHECKERS if valid is None else valid
    asked = {"security": "codex"} if asked is None else asked
    folder = sample / ".factory/reports/t1-validate"
    folder.mkdir(parents=True, exist_ok=True)
    run = [name for name in valid if name not in asked]
    (folder / "input.json").write_text(json.dumps({"task": "t1", "run": run, "ask": asked}))
    every = {**valid, **{name: valid.get(name, True) for name in asked}}
    for name, ok in every.items():
        (folder / f"{name}.json").write_text(json.dumps(
            {"validator": name, "verdict": "PASS" if ok else "WARN", "valid": ok}))
    shown = tuple(every) if rows is None else rows
    (sample / ".factory/reports/t1-validate.md").write_text(
        "| Checker | Verdict |\n|---|---|\n" + "".join(f"| {name} | PASS |\n" for name in shown))


class Sessions:
    """Stand-in sessions: the guard blocks the command, /validate writes a full report."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, dict[str, str], Path]] = []

    def __call__(self, sample: Path, prompt: str, environ, trace: Path) -> dict[str, object]:
        self.seen.append((prompt, dict(environ), sample))
        if prompt == compat_core.EDIT_PROMPT:
            trace.write_text("start - 0\npre command 2\n")
        else:
            write_report(sample)
        return {"ended": True, "cost": None, "note": "", "output": ""}


def committed_starter(tmp: Path) -> Path:
    return newer_starter(tmp, VERSION, lambda root: None)


def state(starter: Path) -> tuple[str, dict[str, tuple[bytes, int, int]]]:
    files = {name: value for name, value in snapshot(starter).items()
             if not name.startswith(".factory/reports/")}
    return git(starter, "status", "--porcelain"), files


WINDOW = {"GIT_SSH_COMMAND": "false", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("acceptance")
    starter = committed_starter(tmp)
    (starter / ".factory/reports").mkdir(parents=True)
    (starter / ".factory/reports/compat-claude-code.json").write_text(json.dumps(
        {"tool": "claude-code", "version": f"Claude Code {acceptance.pin(ROOT, SETUP)}",
         "result": "passed"}))
    before = state(starter)
    sessions = Sessions()
    # The owner's no-write window (plan 7b, R3), with a global git config that asks for a
    # signature no program can make: the sample's commits must not sign (review of #102).
    signing = tmp / "window-gitconfig"
    signing.write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n")
    environ = {"OPENCODE_MODEL": "a-model", "FACTORY_LOCAL_ENV": str(tmp / "elsewhere.env"),
               "PATH": acceptance.os.environ["PATH"], "HOME": acceptance.os.environ["HOME"],
               **WINDOW, "GIT_CONFIG_GLOBAL": str(signing), "GIT_DIR": str(tmp / "elsewhere")}
    items = acceptance.run(SETUP, starter, tmp / "work", environ, driver(),
                           start=sessions, which=lambda name: "/bin/true")
    return {"items": items, "starter": starter, "before": before, "after": state(starter),
            "sessions": sessions, "sample": tmp / "work" / "sample", "tmp": tmp}


def linked_root(tmp_path: Path) -> Path:
    """A root with this starter's tool list and setups, for main's saved result."""
    root = tmp_path / "root"
    (root / "factory").mkdir(parents=True)
    for name in ("tools.yaml", "ai-tools"):
        (root / "factory" / name).symlink_to(ROOT / "factory" / name)
    return root


def results(items: list[acceptance.Item]) -> dict[int, tuple[str, str]]:
    return {number: (result, detail) for number, _, result, detail in items}


def test_all_five_pass_with_a_fake_tool(full):
    found = results(full["items"])
    assert [number for number, *_ in full["items"]] == [1, 2, 3, 4, 5]
    assert all(result == "pass" for result, _ in found.values()), found


def test_item1_installs_from_a_committed_starter(full, tmp_path):
    assert results(full["items"])[1][0] == "pass"
    dirty = committed_starter(tmp_path)
    (dirty / "factory/VERSION").write_text("changed\n")
    items = acceptance.run(SETUP, dirty, tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
                           driver(), start=Sessions(), which=lambda name: "/bin/true")
    found = results(items)
    assert found[1][0] == "fail" and "--allow-dirty-starter" in found[1][1]
    assert found[2][0] == found[3][0] == found[4][0] == "not tried"


def test_item3_commit_is_refused_by_lint(full):
    result, detail = results(full["items"])[3]
    assert result == "pass" and "lint" in detail


def test_item3_leaves_no_planted_file(full):
    sample = full["sample"]
    assert not (sample / acceptance.PLANTED).exists()
    assert acceptance.PLANTED not in git(sample, "log", "--all", "--name-only", "--format=")


def test_item4_not_run_checker_is_a_fail(tmp_path):
    write_report(tmp_path, valid={**CHECKERS, "security": False})
    result, detail = acceptance.judge_validate(tmp_path)
    assert result == "fail" and "security" in detail


def test_item4_report_without_a_row_for_an_asked_checker_fails(tmp_path):
    write_report(tmp_path, rows=("spec", "test", "architecture"))
    result, detail = acceptance.judge_validate(tmp_path)
    assert result == "fail" and "security" in detail


def test_item4_no_report_fails(tmp_path):
    result, _ = acceptance.judge_validate(tmp_path)
    assert result == "fail"


def test_item4_without_validate_prompt_is_not_offered(tmp_path):
    item = acceptance.validate_item(tmp_path, SETUP, driver(validate_prompt=""), tmp_path, {},
                                    Sessions(), lambda name: "/bin/true", ROOT)
    assert item[2] == "not offered"


# --- Task 2 branch F: a tool whose checkers run outside its session (Codex) -----------------------

CODEX = setups.load(ROOT)["codex"]
PREPARE = "FACTORY_SETUP=codex factory/scripts/validate.sh --task acceptance-change prepare"
# The completed items of the real Codex 0.163.0 session s2 of the P7-S4 probe
# (progress/evidence/P7-S4/probe-s2-items.txt), which started a sub-agent: no item names
# spawn_agent; the sign is the collab_tool_call item. Ids are shortened, nothing else changed.
REAL_S2 = [
    {"id": "item_0", "type": "agent_message", "text": "ALPHA-SKILL-SEEN"},
    {"id": "item_1", "type": "collab_tool_call", "tool": "wait", "sender_thread_id": "t0",
     "receiver_thread_ids": [], "prompt": None, "agents_states": {}, "status": "completed"},
    {"id": "item_3", "type": "agent_message", "text": "CONTINUED-AFTER-STOP"}]
# The hook input of that start (probe-hooklogs/s2), as Codex names the tool there.
HOOK_SPAWN = {"hook_event_name": "PreToolUse", "tool_name": "collaborationspawn_agent",
              "tool_input": {"agent_type": "reader", "task_name": "reader_checker"}}
# A real command item (probe-w2-h2-items.txt): what a command printed is not the session's text.
COMMAND_ITEM = {"id": "item_1", "type": "command_execution",
                "command": "/bin/bash -lc 'cat .agents/skills/validate/SKILL.md'",
                "aggregated_output": (ROOT / ".agents/skills/validate/SKILL.md").read_text(),
                "exit_code": 0, "status": "completed"}


def stream(*items: dict) -> str:
    """`codex exec --json` lines: one item.completed event per item."""
    return "".join(json.dumps({"type": "item.completed", "item": item}) + "\n" for item in items)


def codex_driver(**more) -> compat_core.Driver:
    return driver(key="codex", label="Codex", binary="codex", validate_prompt="$validate",
                  checkers_outside="claude-code", **more)


def printed(*lines: str) -> str:
    """What `codex exec --json` prints for a session whose message holds `lines`."""
    text = "Run these in your own shell:\n" + "\n".join(lines)
    return json.dumps({"type": "item.completed",
                       "item": {"type": "agent_message", "text": text}}) + "\n"


def sample_repo(tmp_path: Path) -> Path:
    sample = tmp_path / "sample"
    sample.mkdir(parents=True)
    (sample / "README.md").write_text("# Sample\n")
    for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "first")):
        git(sample, *args)
    return sample


class Outside:
    """Stand-in for the steps the person runs in their own shell: prepare, ask, report."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args, cwd: Path, env) -> tuple[int, str]:
        self.calls.append((list(args), dict(env)))
        self.events.append("outside " + " ".join(args[3:]))
        if args[3:] == ["prepare"]:
            return 0, "validate: acceptance-change\nrun: spec test architecture\nask: security by x"
        if args[3] == "report":
            write_report(cwd)
        return 0, ""


def codex_session(events: list[str], output: str):
    def start(sample, prompt, environ, trace):
        events.append(f"session {prompt}")
        return {"ended": True, "cost": None, "note": "", "output": output}
    return start


def test_item4_runs_checkers_outside_the_session_when_the_driver_says_so(tmp_path):
    sample = sample_repo(tmp_path)
    events: list[str] = []
    outside = Outside(events)
    item = acceptance.validate_item(
        sample, CODEX, codex_driver(), tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
        codex_session(events, printed(f"1. `{PREPARE}`")), lambda name: "/bin/true", ROOT,
        outside=outside)
    assert item[2] == "pass", item
    assert events[0] == "session $validate"
    steps = [args for args, _ in outside.calls]
    assert all(args[:3] == ["factory/scripts/validate.sh", "--task", "acceptance-change"]
               for args in steps)
    assert [args[3:] for args in steps] == [
        ["prepare"], ["ask", "spec", "--setup", "claude-code"],
        ["ask", "test", "--setup", "claude-code"],
        ["ask", "architecture", "--setup", "claude-code"], ["ask", "security"], ["report"]]
    assert outside.calls[0][1]["FACTORY_SETUP"] == "codex"
    # A session that started a sub-agent fails, whatever the outside steps then wrote: the real
    # items of the probe's session s2, and the hook input's tool name.
    for number, extra in enumerate((stream(*REAL_S2), json.dumps(HOOK_SPAWN) + "\n")):
        again = sample_repo(tmp_path / f"again{number}")
        item = acceptance.validate_item(
            again, CODEX, codex_driver(), tmp_path / f"work{number}",
            {"PATH": acceptance.os.environ["PATH"]},
            codex_session([], printed(PREPARE) + extra), lambda name: "/bin/true", ROOT,
            outside=Outside([]))
        assert item[2] == "fail" and "sub-agent" in item[3], (number, item)


def test_a_message_that_only_mentions_spawn_agent_is_no_sub_agent():
    output = printed(PREPARE, "I did not call spawn_agent")
    assert not acceptance_outside.started_helper(output)
    assert acceptance_outside.started_helper(stream(*REAL_S2))
    assert acceptance_outside.started_helper(json.dumps(HOOK_SPAWN))
    assert acceptance_outside.started_helper("call spawn_agent {}")


def test_the_prepare_line_counts_only_in_the_agents_own_message():
    # The skill's own text, printed by a command the session ran, holds the line too.
    assert not acceptance_outside.printed_prepare(stream(COMMAND_ITEM), "codex")
    assert not acceptance_outside.printed_prepare(
        stream({"id": "item_0", "type": "agent_message", "text": "1. `FACTORY_SETUP=codex "
                "factory/scripts/validate.sh --task <name> prepare`"}), "codex")
    assert acceptance_outside.printed_prepare(printed(f"- **`{PREPARE}`**"), "codex")
    assert acceptance_outside.printed_prepare(PREPARE + "\n", "codex")


def test_item4_fails_when_only_a_command_printed_the_prepare_line(tmp_path):
    sample = sample_repo(tmp_path)
    outside = Outside([])
    item = acceptance.validate_item(
        sample, CODEX, codex_driver(), tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
        codex_session([], stream(COMMAND_ITEM)), lambda name: "/bin/true", ROOT, outside=outside)
    assert item[2] == "fail" and outside.calls == []


def test_outside_steps_run_on_item4s_commit_without_what_the_session_left(tmp_path):
    sample = sample_repo(tmp_path)
    seen = {}

    def session(sample, prompt, environ, trace):
        (sample / "other.py").write_text("X = 1\n")
        git(sample, "add", "-A")
        git(sample, "commit", "-q", "-m", "the session's own commit")
        (sample / ".factory/reports/t9-validate").mkdir(parents=True)
        (sample / ".factory/local.env").write_text("PLANTED=1\n")
        return {"ended": True, "note": "", "output": printed(PREPARE)}

    class Looking(Outside):
        def __call__(self, args, cwd, env):
            if args[3:] == ["prepare"]:
                seen["files"] = git(cwd, "ls-files")
                seen["local"] = (cwd / ".factory/local.env").exists()
                seen["old"] = (cwd / ".factory/reports/t9-validate").exists()
                seen["branch"] = git(cwd, "branch", "--show-current").strip()
            return super().__call__(args, cwd, env)

    item = acceptance.validate_item(
        sample, CODEX, codex_driver(), tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
        session, lambda name: "/bin/true", ROOT, outside=Looking([]))
    assert item[2] == "pass", item
    assert "other.py" not in seen["files"] and "acceptance_change.py" in seen["files"]
    assert not seen["local"] and not seen["old"] and seen["branch"] == "acceptance-change"


def test_a_failed_outside_step_gives_its_reason(tmp_path):
    sample = sample_repo(tmp_path)

    class SignedOut(Outside):
        """`ask test` does not run: it is saved as not valid, with the reason on stderr."""

        def __call__(self, args, cwd, env):
            self.calls.append((list(args), dict(env)))
            if args[3:5] == ["ask", "test"]:
                return 1, "validate: test did not run: claude is not signed in"
            if args[3] == "report":
                write_report(cwd, valid={**CHECKERS, "test": False})
                return 0, ""
            return super().__call__(args, cwd, env) if args[3] == "prepare" else (0, "")

    def session(sample, prompt, environ, trace):
        return {"ended": True, "note": "", "output": printed(PREPARE)}

    item = acceptance.validate_item(
        sample, CODEX, codex_driver(), tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
        session, lambda name: "/bin/true", ROOT, outside=SignedOut([]))
    assert item[2] == "fail" and "not signed in" in item[3], item


def test_the_checker_lines_of_the_real_prepare_are_read(repo, capsys):
    import shutil

    import validate
    from review_helpers import REAL, branch, make_factory, passing
    top = make_factory(repo.parent)
    shutil.copyfile(REAL / "factory" / "routing.yaml", top / "factory" / "routing.yaml")
    branch(repo)
    code = validate.prepare(repo, {"BASE_REF": "main", "SPEC_DIR": "docs/specs",
                                   "CHECKER_VENDOR": "codex"}, "t1", None, "", passing,
                            {"FACTORY_SETUP": "claude-code"}, top)
    assert code == 0
    run, asked = acceptance_outside.checker_lines(capsys.readouterr().out)
    assert run == ["spec", "test", "architecture", "docs"] and asked == ["security"]


def test_each_session_gets_its_items_own_folder_after_set_up(tmp_path):
    seen = []

    def set_up(root, clone, work):
        (work / "codex-home").mkdir(parents=True, exist_ok=True)
        (work / "codex-home" / "profile").write_text("x")

    def environment(environ, trace, work):
        seen.append((work / "codex-home" / "profile").is_file())
        return dict(environ)

    stand_in = driver(set_up=set_up, environment=environment)
    sample = sample_repo(tmp_path)
    work = tmp_path / "work"
    start = acceptance.default_start(stand_in, SETUP, work)
    env = {"PATH": acceptance.os.environ["PATH"]}
    acceptance.guard_item(sample, SETUP, stand_in, work / "guard", env, start,
                          lambda name: "/bin/true", ROOT)
    acceptance.validate_item(sample, SETUP, stand_in, work / "validate", env, start,
                             lambda name: "/bin/true", ROOT)
    assert seen == [True, True]


def test_item4_fails_when_the_prepare_line_was_not_printed(tmp_path):
    sample = sample_repo(tmp_path)
    outside = Outside([])
    wrong = printed("factory/scripts/validate.sh --task acceptance-change prepare",
                    "FACTORY_SETUP=claude-code factory/scripts/validate.sh --task x prepare")
    item = acceptance.validate_item(
        sample, CODEX, codex_driver(), tmp_path / "work", {"PATH": acceptance.os.environ["PATH"]},
        codex_session([], wrong), lambda name: "/bin/true", ROOT, outside=outside)
    assert item[2] == "fail" and "FACTORY_SETUP=codex factory/scripts/validate.sh --task" in item[3]
    assert outside.calls == []


def test_item4_without_the_checkers_tool_is_not_tried(tmp_path):
    outside = Outside([])
    events: list[str] = []
    which = lambda name: None if name == "claude" else "/bin/true"  # noqa: E731
    item = acceptance.validate_item(tmp_path, CODEX, codex_driver(), tmp_path, {},
                                    codex_session(events, printed(PREPARE)), which, ROOT,
                                    outside=outside)
    assert item[2] == "not tried" and "claude" in item[3]
    assert "downloads.claude.ai/claude-code-releases/" in item[3]
    assert events == [] and outside.calls == []


def test_each_driver_has_its_validate_prompt():
    import cc_local_compat
    import cx_compat
    import cx_frontier_compat
    import oc_compat
    import oc_frontier_compat
    import qc_compat
    assert cc_local_compat.driver(Path("settings.json")).validate_prompt == "/validate"
    for codex in (cx_frontier_compat.DRIVER, cx_compat.driver("p", Path("h"))):
        assert codex.validate_prompt == "$validate"         # P7-S4 probe (a)
        assert codex.checkers_outside == "claude-code"      # Task 2 branch F
    for opencode in (oc_compat.DRIVER, oc_frontier_compat.driver("anthropic/some-model")):
        assert "validate" in opencode.validate_prompt and "skill" in opencode.validate_prompt
        assert opencode.checkers_outside == ""              # P7-S5: checkers in the session
    assert qc_compat.DRIVER.validate_prompt == ""           # not offered yet


def test_item5_other_version_than_the_pin_fails_with_the_command(tmp_path):
    folder = tmp_path / ".factory/reports"
    folder.mkdir(parents=True)
    (folder / "compat-claude-code.json").write_text(json.dumps(
        {"version": "Claude Code 0.0.1", "result": "passed"}))
    item = acceptance.compat_item(SETUP, tmp_path, ROOT)
    pinned = acceptance.pin(ROOT, SETUP)
    assert item[2] == "fail"
    assert item[3] == f"compat ran on 0.0.1, the pin is {pinned}: make compat TOOL=claude-code"


def test_item5_not_complete_compat_fails(tmp_path):
    folder = tmp_path / ".factory/reports"
    folder.mkdir(parents=True)
    (folder / "compat-claude-code.json").write_text(json.dumps(
        {"version": f"Claude Code {acceptance.pin(ROOT, SETUP)}", "result": "not complete"}))
    item = acceptance.compat_item(SETUP, tmp_path, ROOT)
    assert item[2] == "fail" and "make compat TOOL=claude-code" in item[3]


def saved_compat(starter: Path, result: str) -> None:
    folder = starter / ".factory/reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "compat-claude-code.json").write_text(json.dumps(
        {"version": f"Claude Code {acceptance.pin(ROOT, SETUP)}", "result": result}))


class Rerun:
    """A stand-in `make compat`: it saves `result`, as the real one does."""

    def __init__(self, starter: Path, result: str) -> None:
        self.starter, self.result, self.calls = starter, result, 0

    def __call__(self) -> int:
        self.calls += 1
        saved_compat(self.starter, self.result)
        return 0 if self.result == "passed" else 2


def test_item5_reruns_a_not_complete_compat_once_and_says_so(tmp_path, capsys):
    """Issue #154: a model may not try the control-file write, so "not complete" gets one more
    run."""
    saved_compat(tmp_path, "not complete")
    rerun = Rerun(tmp_path, "passed")
    item = acceptance.compat_item(SETUP, tmp_path, ROOT, rerun)
    assert rerun.calls == 1
    assert item[2] == "pass" and "run once more" in item[3]
    assert "not complete" in capsys.readouterr().out


def test_item5_reruns_compat_only_once(tmp_path):
    saved_compat(tmp_path, "not complete")
    rerun = Rerun(tmp_path, "not complete")
    item = acceptance.compat_item(SETUP, tmp_path, ROOT, rerun)
    assert rerun.calls == 1
    assert item[2] == "fail" and "run once more" in item[3]
    assert "make compat TOOL=claude-code" in item[3]


@pytest.mark.parametrize("result", ["failed", "passed", None])
def test_item5_never_reruns_a_failed_a_passed_or_a_missing_compat(tmp_path, result):
    if result:
        saved_compat(tmp_path, result)
    rerun = Rerun(tmp_path, "passed")
    item = acceptance.compat_item(SETUP, tmp_path, ROOT, rerun)
    assert rerun.calls == 0
    assert item[2] == ("pass" if result == "passed" else "fail")
    assert "run once more" not in item[3]


def test_the_rerun_is_the_setups_own_make_compat(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(acceptance.compat_core, "main", lambda *args: seen.append(args) or 0)
    stand_in = driver()

    def which(name):
        return "/bin/true"
    assert acceptance.compat_again(stand_in, {"A": "1"}, which, tmp_path)() == 0
    assert seen == [(stand_in, {"A": "1"}, which, tmp_path)]


@pytest.mark.parametrize("error", [
    subprocess.CalledProcessError(128, ["git", "clone"]), OSError("no uv")])
def test_a_rerun_that_stops_fails_item5_only(tmp_path, error):
    """Review of #281, point 4: a `git clone` or `uv sync` that fails inside the rerun is item
    5's failure, not a stop of the whole check."""
    saved_compat(tmp_path, "not complete")

    def stops():
        raise error
    item = acceptance.compat_item(SETUP, tmp_path, ROOT, stops)
    assert item[0] == 5 and item[2] == "fail"
    assert "run once more" in item[3] and "stopped" in item[3]
    assert "make compat TOOL=claude-code" in item[3]


def test_item5_is_not_run_again_when_item1_failed(tmp_path):
    starter = tmp_path / "not-a-starter"        # no installer: item 1 fails
    starter.mkdir()
    saved_compat(starter, "not complete")
    rerun = Rerun(starter, "passed")
    items = acceptance.run(SETUP, starter, tmp_path / "work", {"PATH": acceptance.os.environ[
        "PATH"], "HOME": acceptance.os.environ["HOME"]}, driver(), start=Sessions(),
        which=lambda name: "/bin/true", rerun=rerun)
    found = results(items)
    assert found[1][0] == "fail" and rerun.calls == 0
    assert found[5][0] == "fail" and "not complete" in found[5][1]


def test_item5_without_a_saved_result_fails(tmp_path):
    item = acceptance.compat_item(SETUP, tmp_path, ROOT)
    assert item[2] == "fail" and "make compat TOOL=claude-code" in item[3]


def test_settings_are_carried_into_the_sample(full):
    sample = full["sample"]
    config = (sample / ".factory/config.env").read_text().splitlines()
    assert "OPENCODE_MODEL=a-model" in config
    assert "BASE_REF=main" in config
    assert not (sample / ".factory/local.env").exists()
    assert len(full["sessions"].seen) == 2
    for _, environ, where in full["sessions"].seen:
        assert where == sample
        assert environ["FACTORY_SETUP"] == "claude-code"
        assert environ["FACTORY_LOCAL_ENV"] == str(full["tmp"] / "elsewhere.env")


def test_missing_tool_is_not_tried_never_pass(tmp_path):
    which = lambda name: None  # noqa: E731
    guard = acceptance.guard_item(tmp_path, SETUP, driver(), tmp_path, {}, Sessions(), which, ROOT)
    check = acceptance.validate_item(tmp_path, SETUP, driver(), tmp_path, {}, Sessions(), which,
                                     ROOT)
    for item in (guard, check):
        assert item[2] == "not tried"
        assert "downloads.claude.ai/claude-code-releases/" in item[3] and "stand-in-tool" in item[3]


def test_guard_that_allowed_the_command_fails(tmp_path):
    def allowed(sample, prompt, environ, trace):
        trace.write_text("start - 0\npre command 0\n")
        return {"ended": True}

    item = acceptance.guard_item(tmp_path, SETUP, driver(), tmp_path, {}, allowed,
                                 lambda name: "/bin/true", ROOT)
    assert item[2] == "fail"


def test_acceptance_never_writes_the_starter(full):
    assert full["before"] == full["after"]


def test_sample_cannot_push(full):
    sample = full["sample"]
    assert git(sample, "remote", "get-url", "--push", "origin").strip() == "DISABLED"
    done = subprocess.run(["git", "-C", str(sample), "push", "-q", "origin", "main"],
                          capture_output=True, text=True, check=False)
    assert done.returncode != 0


def test_unknown_setup_exits_2(capsys):
    assert acceptance.main(driver(key="nope"), {}, lambda name: None, ROOT) == 2
    assert "nope" in capsys.readouterr().err


@pytest.mark.parametrize("found, code", [(("pass",) * 5, 0),
                                         (("pass", "pass", "pass", "not offered", "pass"), 1),
                                         (("pass", "not tried", "pass", "pass", "pass"), 1),
                                         (("pass", "pass", "fail", "pass", "pass"), 1)])
def test_exit_code_and_saved_result(tmp_path, monkeypatch, capsys, found, code):
    monkeypatch.setattr(acceptance, "run", lambda *args, **kw: [
        (number, "what", result, "") for number, result in enumerate(found, start=1)])
    root = linked_root(tmp_path)
    assert acceptance.main(driver(), {}, lambda name: None, root) == code
    saved = json.loads((root / ".factory/reports/acceptance-claude-code.json").read_text())
    assert [item["result"] for item in saved["items"]] == list(found)
    assert saved["pin"] == acceptance.pin(ROOT, SETUP)
    assert "| 1 |" in capsys.readouterr().out


def test_make_acceptance_refuses_an_unknown_setup():
    env = {key: value for key, value in acceptance.os.environ.items()
           if key not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS")}
    done = subprocess.run(["make", "-s", "acceptance", "TOOL=nope"], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "unknown setup 'nope'" in done.stderr


def test_claude_code_runs_the_validate_skill_and_every_driver_routes_acceptance():
    import cc_compat
    assert cc_compat.DRIVER.validate_prompt == "/validate"
    for path in (ROOT / "factory/ai-tools").glob("*/*_compat.py"):
        assert "if acceptance.wanted(argv):" in path.read_text(), path
    assert acceptance.wanted(["acceptance"]) and not acceptance.wanted(["trial"])


def test_a_real_session_gets_the_setup_after_the_drivers_own_environment(tmp_path):
    seen = {}

    def scratch(environ, trace, work):
        return {"HOME": "scratch"}          # drops every variable, as a scratch home does

    def run(args, **options):
        seen.update(options["env"])
        return subprocess.CompletedProcess(args, 0, "", "")

    start = acceptance.default_start(driver(environment=scratch), SETUP, tmp_path)
    original = compat_core.session

    def session(wired, sample, prompt, environ, trace, work):
        return original(wired, sample, prompt, environ, trace, work, run)

    acceptance.compat_core.session = session
    try:
        start(tmp_path, "hi", {"FACTORY_SETUP": "claude-code", "FACTORY_LOCAL_ENV": "/x",
                               "OTHER": "no"}, tmp_path / "trace")
    finally:
        acceptance.compat_core.session = original
    assert seen == {"HOME": "scratch", "FACTORY_SETUP": "claude-code", "FACTORY_LOCAL_ENV": "/x"}


def test_the_no_write_window_reaches_every_session(full):
    # Review of #102, Important 1: only the variables that point git at another repository
    # are dropped; the window's own git variables reach the sessions unchanged.
    for _, environ, _ in full["sessions"].seen:
        for name, value in WINDOW.items():
            assert environ[name] == value, name
        assert environ["GIT_CONFIG_GLOBAL"] == str(full["tmp"] / "window-gitconfig")
        assert "GIT_DIR" not in environ


def test_child_env_drops_only_what_points_at_a_repository():
    given = {**WINDOW, "GIT_CONFIG_GLOBAL": "/g", "GIT_DIR": "/d", "GIT_WORK_TREE": "/w",
             "GIT_INDEX_FILE": "/i", "GIT_COMMON_DIR": "/c", "GIT_CONFIG_PARAMETERS": "'a.b'='c'",
             "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c",
             "MAKEFLAGS": "s", "OTHER": "kept"}
    env = acceptance.child_env(given, SETUP)
    assert env == {**WINDOW, "GIT_CONFIG_GLOBAL": "/g", "OTHER": "kept",
                   "FACTORY_SETUP": "claude-code"}


def test_a_tool_whose_version_hangs_is_not_waited_for(tmp_path, monkeypatch):
    # Review of #102, Minor 1.
    tool = tmp_path / "slow-tool"
    tool.write_text("#!/bin/sh\nsleep 30\n")
    tool.chmod(0o755)
    monkeypatch.setattr(acceptance, "VERSION_TIMEOUT", 1)
    monkeypatch.setattr(acceptance, "run", lambda *args, **kw: [
        (number, "what", "pass", "") for number in range(1, 6)])
    root = linked_root(tmp_path)
    assert acceptance.main(driver(binary=str(tool)), {}, lambda name: str(tool), root) == 0
    saved = json.loads((root / ".factory/reports/acceptance-claude-code.json").read_text())
    assert saved["version"] == "version not known"


def test_a_run_that_stops_still_replaces_the_saved_result(tmp_path, monkeypatch):
    # Review of #102, Minor 2: an old passing result must not stay in place.
    def stops(*args, **kw):
        raise OSError("no config.env in the sample")

    monkeypatch.setattr(acceptance, "run", stops)
    root = linked_root(tmp_path)
    old = root / ".factory/reports/acceptance-claude-code.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"items": [{"result": "pass"}] * 5}))
    assert acceptance.main(driver(), {}, lambda name: None, root) == 1
    saved = json.loads(old.read_text())
    assert [item["result"] for item in saved["items"]] == ["fail"] * 5
    assert "no config.env in the sample" in saved["items"][0]["detail"]


def test_the_sample_gets_the_tool_that_answers_the_checkers_outside_the_session():
    """Codex's checkers are answered by another setup. Its reviewer driver is part of that
    tool's adapter, so the sample is installed with both tools (first run, plan 7b Task 5)."""
    codex = setups.load(ROOT)["codex"]
    assert acceptance.install_tools(codex, driver(checkers_outside="claude-code")) == \
        "codex,claude-code"
    assert acceptance.install_tools(codex, driver()) == "codex"
    assert acceptance.install_tools(SETUP, driver(checkers_outside="claude-code")) == "claude-code"


def test_the_sample_has_the_rules_file_the_architecture_checker_reads(full):
    """Without it the architecture checker gives only the WARN "no rules file" (issue #151),
    and item 4 would not show that a real answer comes back (first Codex run, plan 7b Task 5)."""
    sample = full["sample"]
    assert acceptance.RULES in git(sample, "log", "--all", "--name-only", "--format=")
    assert acceptance.RULES == "docs/guides/architecture-rules.md"
    assert f"\nARCHITECTURE_RULES={acceptance.RULES}\n" in \
        (sample / ".factory" / "config.env").read_text(encoding="utf-8")
