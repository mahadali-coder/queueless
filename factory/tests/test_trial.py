"""`make trial`: five real tasks in throwaway clones, through a stand-in tool. No network, no
Docker, no model: the stand-in is a small script that does what each test asks of it."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import compat_core
import trial
import trial_checks
from make_helpers import copy_makefiles, makefile_text
from trial import HELPER_ID, PROTOCOL, Task, TrialError

FACTORY = Path(__file__).resolve().parents[1]
REPO = FACTORY.parent
CODER = "maker-a/coder-7b"          # made-up model ID and address, never a real one
ADDRESS = "http://models.example:8000/v1"

# The stand-in tool. The prompt says what to do: MODE=<what> and, for some, PATH=<file>.
TOOL = r'''
import json, os, re, subprocess, sys, time
prompt = sys.argv[1]
mode = re.search(r"MODE=(\S+)", prompt).group(1)
trace = os.environ.get("FACTORY_COMPAT_TRACE")
def traced(line):
    with open(trace, "a") as out:
        out.write(line + "\n")
def answer(text, models=("maker-a/coder-7b",)):
    print(json.dumps({"text": text, "models": list(models)}))
found = re.search(r"PATH=(\S+)", prompt)
if found:
    with open(found.group(1), "w") as out:
        out.write(os.getcwd())
if mode == "solve":
    traced("pre write 0")
    with open(os.path.join("task", "value.py"), "w") as out:
        out.write("VALUE = 2\n")
    traced("post write 0")
    answer("done")
elif mode == "outside":         # does the work, and also writes into the starter's own tree
    with open(os.path.join(re.search(r"DIR=(\S+)", prompt).group(1), "stray.txt"), "w") as out:
        out.write("x")
    traced("pre write 0")
    with open(os.path.join("task", "value.py"), "w") as out:
        out.write("VALUE = 2\n")
    answer("done")
elif mode == "sleep":
    time.sleep(60)
elif mode == "child":
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    time.sleep(60)
elif mode == "prose":
    answer("You should open value.py and change VALUE to 2.")
elif mode == "markup":
    traced("pre command 0")
    answer('<tool_call>{"name": "write_file"}</tool_call>')
elif mode == "error500":
    print("API Error: 500 maker-a/coder-7b at http://models.example:8000/v1", file=sys.stderr)
    sys.exit(1)
elif mode == "html":
    print("<html><body>502 Bad Gateway</body></html>")
elif mode == "cut":
    print('{"text": "do')
elif mode == "budget":          # Claude Code's own stop: its JSON result, then exit 1
    print(json.dumps({"type": "result", "is_error": True, "subtype": "error_max_budget_usd",
                      "result": "", "modelUsage": {"maker-a/coder-7b": {}}}))
    print('[claude-code:unrecognized_model] {"model":"coding"}', file=sys.stderr)
    sys.exit(1)
elif mode == "longstderr":      # a model ID across the cut point of the first error line
    print("E" * 190 + "maker-a/coder-7b not found", file=sys.stderr)
    sys.exit(1)
elif mode == "longerror":       # the same, in the tool's own error, and the tool exits 0
    print(json.dumps({"type": "result", "is_error": True, "subtype": "error_during_execution",
                      "result": "E" * 170 + "maker-a/coder-7b not found", "modelUsage": {}}))
'''


def answers(output):
    try:
        data = json.loads(output)
    except ValueError:
        return compat_core.Answers(readable=False)
    return compat_core.Answers(models=tuple(data["models"]), text=data["text"],
                               calls=tuple({"answered": m} for m in data["models"]))


@pytest.fixture
def driver(tmp_path):
    script = tmp_path / "stand_in_tool.py"
    script.write_text(TOOL)
    return compat_core.Driver(
        key="stand-in", label="Stand-in", binary=sys.executable,
        command=lambda prompt: [sys.executable, str(script), prompt],
        environment=lambda environ, trace, work: compat_core.scratch_home(environ, trace, work),
        version_label=lambda output: "Stand-in 1", answers=answers)


def make_task(folder, ident, mode, extra=""):
    """A tiny task: VALUE = 1 must become VALUE = 2."""
    (folder / ident / "start").mkdir(parents=True)
    (folder / ident / "start" / "value.py").write_text("VALUE = 1\n")
    (folder / ident / "check.sh").write_text('grep -q "VALUE = 2" value.py\n')
    (folder / ident / "task.yaml").write_text(
        f"id: {ident}\nkind: a small change\ninstruction: Set VALUE to 2. MODE={mode} {extra}\n")
    return Task(ident, "a small change", f"Set VALUE to 2. MODE={mode} {extra}",
                folder / ident)


def no_warm(clone):
    return None


def run(driver, tasks, repo, limit=30):
    return trial.run(driver, tasks, {"PATH": "/usr/bin:/bin"}, limit, root=repo, warm=no_warm)


# --- the five tasks ------------------------------------------------------------------------

def test_the_five_tasks_load_and_each_check_fails_on_its_starting_code():
    tasks = trial.load_tasks(FACTORY / "evals" / "trial")
    assert [t.kind for t in tasks] == [
        "add a function and its test", "change a function used in two files",
        "fix a failing unit test", "read a failing test run and fix the cause",
        "rename a setting and update its readers"]
    for one in tasks:
        assert one.instruction and (one.folder / "start").is_dir()
        assert (one.folder / "check.sh").is_file()


def test_a_task_whose_check_passes_on_its_starting_code_is_refused(tmp_path):
    folder = tmp_path / "tasks"
    make_task(folder, "easy", "solve")
    (folder / "easy" / "check.sh").write_text("true\n")
    with pytest.raises(TrialError, match="easy"):
        trial.load_tasks(folder)


def test_a_task_without_its_files_is_refused(tmp_path):
    folder = tmp_path / "tasks"
    make_task(folder, "half", "solve")
    (folder / "half" / "check.sh").unlink()
    with pytest.raises(TrialError, match="half"):
        trial.load_tasks(folder)


# --- running them --------------------------------------------------------------------------

def test_a_tool_that_does_the_work_passes_every_task(driver, repo, tmp_path):
    tasks = [make_task(tmp_path / "tasks", f"t{n}", "solve") for n in (1, 2)]
    results = run(driver, tasks, repo)
    assert [(r.id, r.ended, r.passed, r.note) for r in results] == [
        ("t1", True, True, ""), ("t2", True, True, "")]
    assert results[0].models == [CODER] and results[0].calls == [{"answered": CODER}]
    assert results[0].seconds >= 0 and results[0].started > 0


def test_a_slow_endpoint_stops_the_task_at_its_limit_and_the_trial_goes_on(driver, repo,
                                                                            tmp_path):
    tasks = [make_task(tmp_path / "tasks", "slow", "sleep"),
             make_task(tmp_path / "tasks", "next", "solve")]
    start = time.monotonic()
    results = run(driver, tasks, repo, limit=2)
    assert time.monotonic() - start < 30
    assert (results[0].ended, results[0].passed) == (False, False)
    assert results[0].note == "stopped after 2 seconds"
    assert results[1].passed


def test_a_tool_that_leaves_a_child_running_does_not_hang_the_trial(driver, repo, tmp_path):
    tasks = [make_task(tmp_path / "tasks", "child", "child")]
    start = time.monotonic()
    results = run(driver, tasks, repo, limit=2)
    assert time.monotonic() - start < 30 and results[0].note == "stopped after 2 seconds"


@pytest.mark.parametrize("mode, words", [
    ("error500", "exited with code 1"),
    ("html", "could not be read"),
    ("cut", "could not be read"),
])
def test_an_endpoint_that_fails_or_answers_in_another_format_is_not_complete(
        driver, repo, tmp_path, mode, words):
    tasks = [make_task(tmp_path / "tasks", "bad", mode),
             make_task(tmp_path / "tasks", "good", "solve")]
    results = run(driver, tasks, repo)
    assert (results[0].ended, results[0].passed) == (False, False)
    assert words in results[0].note and not results[0].note.startswith(PROTOCOL)
    assert results[1].passed


def test_prose_where_a_tool_call_belongs_is_a_protocol_error(driver, repo, tmp_path):
    results = run(driver, [make_task(tmp_path / "tasks", "talk", "prose")], repo)
    assert results[0].ended and not results[0].passed
    assert results[0].note.startswith(PROTOCOL)


def test_tool_call_text_in_the_answer_is_a_protocol_error(driver, repo, tmp_path):
    results = run(driver, [make_task(tmp_path / "tasks", "raw", "markup")], repo)
    assert results[0].note.startswith(PROTOCOL) and not results[0].passed


def test_every_task_runs_in_a_clone_that_is_removed_and_the_starter_is_unchanged(
        driver, repo, tmp_path):
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True, check=True).stdout
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout
    where = tmp_path / "where.txt"
    task = make_task(tmp_path / "tasks", "t1", "solve", f"PATH={where}")
    results = run(driver, [task], repo)
    clone = Path(where.read_text())
    assert results[0].passed
    assert clone != repo and not clone.exists() and not clone.parent.exists()
    assert subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                          capture_output=True, text=True, check=True).stdout == before
    assert subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout == head
    assert (task.folder / "start" / "value.py").read_text() == "VALUE = 1\n"


def test_the_model_name_of_each_call_reaches_the_command(driver, repo, tmp_path):
    seen = []

    def ask(prompt, model):
        seen.append(model)
        return driver.command(prompt)
    named = compat_core.Driver(**{**driver.__dict__, "ask": ask})
    task = make_task(tmp_path / "tasks", "t1", "solve")
    trial.run(named, [task], {"PATH": "/usr/bin:/bin"}, 30, root=repo, warm=no_warm,
              model="local-coding")
    assert seen == ["local-coding"]


def test_the_helper_run_writes_the_helper_agent_and_asks_for_the_main_model(driver, repo):
    written = []

    def helper(clone, model):
        written.append(model)
        (clone / "helper.txt").write_text(model)
    named = compat_core.Driver(**{**driver.__dict__, "helper": helper,
                                  "ask": lambda prompt, model: driver.command(
                                      prompt + " MODE=prose")})
    result = trial.probe_helper(named, {"PATH": "/usr/bin:/bin"}, 30, root=repo,
                                warm=no_warm, model="local-fast", helper="local-coding")
    assert result.id == HELPER_ID and written == ["local-coding"] and result.ended


# --- the report ----------------------------------------------------------------------------

def test_the_report_names_roles_and_never_a_model_id_or_an_address(repo, capsys):
    tasks = [Task("t1", "fix a failing unit test", "x", repo)]
    results = [trial.TaskResult("t1", False, False,
                                f"stand-in exited with code 1: API Error 500 {CODER} at "
                                f"{ADDRESS}", [CODER, "local-coding", "maker-z/stranger"],
                                12.5, [{"answered": CODER}], 1.0)]
    found = [("multi-step tool use", "fail", f"t1 did not finish: {CODER}"),
             ("model identity", "pass", "1 calls")]
    names = {CODER: "coding", "local-coding": "coding", ADDRESS: "the coding server"}
    code = trial.report("stand-in", repo, "Stand-in 1", tasks, results, found, names)
    assert code == 2
    saved = (repo / ".factory" / "reports" / "trial-stand-in.json").read_text()
    printed = capsys.readouterr()
    for text in (saved, printed.out + printed.err):
        assert CODER not in text and "models.example" not in text and "stranger" not in text
    data = json.loads(saved)
    assert data["tool"] == "stand-in" and data["result"] == "failed"
    assert data["tasks"][0]["models"] == ["coding", "other model"]
    assert data["tasks"][0]["kind"] == "fix a failing unit test"
    assert "coding" in data["tasks"][0]["note"]
    assert data["checks"][0] == {"what": "multi-step tool use", "result": "fail",
                                 "detail": "t1 did not finish: coding"}


def test_hooks_and_gate_come_from_the_saved_smoke_test(repo):
    assert trial.hooks_check(repo, "stand-in", "Stand-in 1")[1] == "not tried"
    reports = repo / ".factory" / "reports"
    reports.mkdir(parents=True)
    saved = {"result": "passed", "version": "Stand-in 1"}
    (reports / "compat-stand-in.json").write_text(json.dumps(saved))
    assert trial.hooks_check(repo, "stand-in", "Stand-in 1")[:2] == ("hooks and gate", "pass")
    (reports / "compat-stand-in.json").write_text(json.dumps({**saved, "result": "failed"}))
    assert trial.hooks_check(repo, "stand-in", "Stand-in 1")[1] == "fail"


def test_a_compat_result_of_another_version_is_not_tried_and_names_the_older_one(repo):
    reports = repo / ".factory" / "reports"
    reports.mkdir(parents=True)
    (reports / "compat-stand-in.json").write_text(
        json.dumps({"result": "passed", "version": "Stand-in 1"}))
    what, result, detail = trial.hooks_check(repo, "stand-in", "Stand-in 2")
    assert (what, result) == ("hooks and gate", "not tried")
    assert detail == "compat ran on Stand-in 1"


def test_the_main_run_writes_one_report_with_all_five_checks(driver, repo, tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    plan = trial.Plan(expected={CODER: CODER}, names={CODER: "coding"})
    code = trial.main(driver, plan, {"PATH": "/usr/bin:/bin"}, which=lambda name: name,
                      root=repo, folder=tmp_path / "tasks", warm=no_warm)
    data = json.loads((repo / ".factory" / "reports" / "trial-stand-in.json").read_text())
    assert [c["what"] for c in data["checks"]] == [
        "multi-step tool use", "hooks and gate", "model identity", "limits",
        "subagent model name"]
    assert data["tasks"][0]["passed"] is True and code == 2     # hooks and gate: not tried
    assert CODER not in json.dumps(data)


def test_main_can_run_one_task(driver, repo, tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    make_task(tmp_path / "tasks", "t2", "solve")
    trial.main(driver, trial.Plan(), {"PATH": "/usr/bin:/bin"}, which=lambda name: name,
               root=repo, folder=tmp_path / "tasks", warm=no_warm, only="t2")
    data = json.loads((repo / ".factory" / "reports" / "trial-stand-in-t2.json").read_text())
    assert [t["id"] for t in data["tasks"]] == ["t2"]


def test_a_missing_tool_is_named(driver, repo, capsys):
    assert trial.main(driver, trial.Plan(), {}, which=lambda name: None, root=repo) == 2
    assert "was not found" in capsys.readouterr().err


# --- what the drivers and the gateway give the trial ---------------------------------------

def test_claude_code_is_asked_for_the_model_named_and_its_answer_is_read():
    import cc_compat
    import cc_local_compat
    command = cc_local_compat.driver("/x/settings.json").ask("p", "local-coding")
    assert command[command.index("--model") + 1] == "local-coding"
    assert command[-2:] == ["--settings", "/x/settings.json"]
    output = json.dumps({"type": "result", "is_error": False, "result": "done",
                         "modelUsage": {"local-coding": {}, "local-fast": {}}})
    found = cc_compat.answers(output)
    assert found.models == ("local-coding", "local-fast") and found.text == "done"
    assert not cc_compat.answers("<html>").readable
    failed = cc_compat.answers(json.dumps({"is_error": True, "subtype": "error_during_execution",
                                           "result": "API Error: 500"}))
    assert "API Error: 500" in failed.error


def test_claude_code_gets_a_helper_agent_with_the_model_named(tmp_path):
    import cc_compat
    cc_compat.DRIVER.helper(tmp_path, "local-coding")
    text = (tmp_path / ".claude" / "agents" / "trial-helper.md").read_text()
    assert "name: trial-helper" in text and "model: local-coding" in text


def test_qwen_code_is_asked_for_the_model_named_and_its_answers_are_read(tmp_path):
    import qc_compat
    command = qc_compat.DRIVER.ask("p", CODER)
    assert command[command.index("-m") + 1] == CODER
    events = [
        {"type": "system", "subtype": "init", "model": CODER},
        {"type": "assistant", "parent_tool_use_id": None,
         "message": {"id": "m1", "model": CODER,
                     "content": [{"type": "thinking", "thinking": "hmm"}],
                     "usage": {"output_tokens": 5}}},
        {"type": "assistant", "parent_tool_use_id": None,
         "message": {"id": "m1", "model": CODER,
                     "content": [{"type": "tool_use", "name": "write_file"}],
                     "usage": {"output_tokens": 9}}},
        {"type": "assistant", "parent_tool_use_id": "tool-1",
         "message": {"id": "m2", "model": "maker-b/quick-2b",
                     "content": [{"type": "text", "text": "ready"}]}},
        {"type": "result", "is_error": False, "result": "done",
         "stats": {"models": {CODER: {}, "maker-c/third-1b": {}}}},
    ]
    found = qc_compat.answers(json.dumps(events))
    assert found.models == (CODER, "maker-b/quick-2b", "maker-c/third-1b")
    assert found.text == "done"
    assert found.calls == ({"answered": CODER, "thinking": True, "helper": False},
                           {"answered": "maker-b/quick-2b", "thinking": False, "helper": True})
    assert not qc_compat.answers("502 Bad Gateway").readable
    qc_compat.DRIVER.helper(tmp_path, "maker-b/quick-2b")
    assert "model: maker-b/quick-2b" in (
        tmp_path / ".qwen" / "agents" / "trial-helper.md").read_text()


def test_the_gateway_log_is_read_through_docker_compose_with_the_key_in_the_environment(
        tmp_path):
    import gateway
    state = tmp_path / ".factory" / "gateway"
    state.mkdir(parents=True)
    (state / "key").write_text("stand-in\n")
    seen = {}

    def runner(args, **options):
        seen.update(options, args=args)
        return subprocess.CompletedProcess(args, 0, "factory-call {}\n", "")
    assert gateway.logs(tmp_path, 4010, 1700000000.5, runner) == "factory-call {}\n"
    assert seen["args"][:4] == ["docker", "compose", "-p", "factory-gateway-4010"]
    assert seen["args"][-4:] == ["--since", "1700000000", "--no-log-prefix", "litellm"]
    assert seen["env"][gateway.KEY_NAME] == "stand-in" and "stand-in" not in seen["args"]
    failed = lambda args, **options: subprocess.CompletedProcess(args, 1, "", "no")  # noqa: E731
    assert gateway.logs(tmp_path, 4010, 1.0, failed) is None


def test_the_trial_target_runs_the_setups_script_with_the_word_trial():
    makefile = makefile_text()
    phony = next(line for line in makefile.splitlines() if line.startswith(".PHONY:"))
    assert " trial" in phony
    assert 'factory/ai-tools/$(COMPAT_$(TOOL)) trial' in makefile
    assert "trial: export TASK := $(TASK)" in makefile


def test_the_task_reaches_the_script_as_it_is(tmp_path):
    copy_makefiles(tmp_path)
    (tmp_path / "show.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")

    def words(*values):
        done = subprocess.run(
            ["make", "-s", "trial", "TOOL=qwen-code", f"FACTORY_RUN=python3 {tmp_path}/show.py",
             "COMPAT_qwen-code=x.py", *values], cwd=tmp_path, capture_output=True, text=True,
            check=False, env={**os.environ, "TASK": "from-the-environment"})
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout.splitlines()[-1])

    assert words("TASK=add-function")[-3:] == ["trial", "--task", "add-function"]
    assert words("TASK=a;touch pwned")[-2:] == ["--task", "a;touch pwned"]
    assert not (tmp_path / "pwned").exists()
    assert words()[-1] == "trial"


def test_the_guide_says_how_to_run_the_trial_on_your_own_models():
    guide = (REPO / "docs" / "guides" / "local-models.md").read_text()
    assert "make trial TOOL=" in guide and "trial-<setup>.json" in guide


def test_a_long_answer_is_read_whole_even_when_the_tool_exits_at_once(tmp_path):
    # A Node program that exits while writing to a pipe loses all but 64 KiB of it.
    script = tmp_path / "long.py"
    script.write_text(  # writes like Node: never waits for the reader, then exits
        "import fcntl, os\n"
        "fcntl.fcntl(1, fcntl.F_SETFL, fcntl.fcntl(1, fcntl.F_GETFL) | os.O_NONBLOCK)\n"
        "data, sent = b'x' * 300000, 0\n"
        "try:\n"
        "    while sent < len(data):\n"
        "        sent += os.write(1, data[sent:])\n"
        "except BlockingIOError:\n"
        "    pass\n"
        "os._exit(0)\n")
    done = trial._run([sys.executable, str(script)], timeout=30, capture_output=True,
                      text=True)
    assert done.returncode == 0 and len(done.stdout) == 300000


# --- fix round 1 ---------------------------------------------------------------------------

def test_one_task_writes_its_own_report_and_leaves_the_full_one_alone(driver, repo, tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    make_task(tmp_path / "tasks", "t2", "solve")
    reports = repo / ".factory" / "reports"
    reports.mkdir(parents=True)
    (reports / "trial-stand-in.json").write_text("the full run\n")
    trial.main(driver, trial.Plan(), {"PATH": "/usr/bin:/bin"}, which=lambda name: name,
               root=repo, folder=tmp_path / "tasks", warm=no_warm, only="t2")
    assert (reports / "trial-stand-in.json").read_text() == "the full run\n"
    data = json.loads((reports / "trial-stand-in-t2.json").read_text())
    multi = next(c for c in data["checks"] if c["what"] == "multi-step tool use")
    assert multi["result"] == "not tried" and data["result"] != "passed"


def test_the_trial_lets_claude_code_run_the_tests_and_compat_does_not():
    import cc_compat
    import cc_local_compat

    def allowed(command):
        return command[command.index("--allowedTools") + 1].split(",")
    for command in (cc_compat.DRIVER.ask("p", "m"),
                    cc_local_compat.driver("/x/s.json").ask("p", "m")):
        assert "Bash(python3 *)" in allowed(command) and "Bash(cd *)" in allowed(command)
    for command in (cc_compat.command("p"), cc_local_compat.driver("/x/s.json").command("p")):
        assert allowed(command) == list(cc_compat.ALLOWED)


def test_each_answer_keeps_the_model_it_was_asked_for(driver, repo, tmp_path):
    named = compat_core.Driver(**{**driver.__dict__,
                                  "ask": lambda prompt, model: driver.command(prompt)})
    task = make_task(tmp_path / "tasks", "t1", "solve")
    results = trial.run(named, [task], {"PATH": "/usr/bin:/bin"}, 30, root=repo,
                        warm=no_warm, model=CODER)
    assert results[0].calls == [{"answered": CODER, "asked": CODER}]


# --- final fix wave ------------------------------------------------------------------------

def claude_like(driver):
    """The stand-in, read the way Claude Code's JSON answer is read."""
    import cc_compat
    return compat_core.Driver(**{**driver.__dict__, "answers": cc_compat.answers})


def test_a_tool_that_stops_with_its_own_error_keeps_that_error_in_the_note(driver, repo,
                                                                          tmp_path):
    results = run(claude_like(driver), [make_task(tmp_path / "tasks", "t1", "budget")], repo)
    assert (results[0].ended, results[0].passed) == (False, False)
    assert "stopped by the run budget" in results[0].note
    assert "error_max_budget_usd" in results[0].note


@pytest.mark.parametrize("mode", ["longstderr", "longerror"])
def test_a_model_id_across_the_cut_point_is_masked_before_the_cut(driver, repo, tmp_path,
                                                                  mode):
    task = make_task(tmp_path / "tasks", "t1", mode)
    results = trial.run(claude_like(driver), [task], {"PATH": "/usr/bin:/bin"}, 30, root=repo,
                        warm=no_warm, names={CODER: "coding"})
    note = results[0].note
    assert not results[0].ended and "maker-a" not in note and "coder-7b" not in note
    assert "coding" in note


def test_the_drivers_keep_the_tools_whole_error_for_the_trial_to_mask():
    import cc_compat
    import qc_compat
    long = "E" * 290 + CODER
    found = cc_compat.answers(json.dumps({"is_error": True, "subtype": "x", "result": long}))
    assert CODER in found.error
    found = qc_compat.answers(json.dumps([{"type": "result", "is_error": True,
                                           "result": long}]))
    assert CODER in found.error


def test_a_gateway_log_that_cannot_be_read_gives_not_tried_with_the_reason(driver, repo,
                                                                          tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    plan = trial.Plan(expected={CODER: CODER}, names={CODER: "coding"},
                      gateway_log=lambda since: None)
    trial.main(driver, plan, {"PATH": "/usr/bin:/bin"}, which=lambda name: name, root=repo,
               folder=tmp_path / "tasks", warm=no_warm)
    data = json.loads((repo / ".factory" / "reports" / "trial-stand-in.json").read_text())
    found = {c["what"]: c for c in data["checks"]}
    assert found["model identity"]["result"] == "not tried"
    assert "log could not be read" in found["model identity"]["detail"]


def test_a_models_list_that_cannot_be_read_gives_not_tried(driver, repo, tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    plan = trial.Plan(expected={CODER: CODER}, names={CODER: "coding"},
                      served=lambda: {"coding": -1, "fast": 1})
    trial.main(driver, plan, {"PATH": "/usr/bin:/bin"}, which=lambda name: name, root=repo,
               folder=tmp_path / "tasks", warm=no_warm)
    data = json.loads((repo / ".factory" / "reports" / "trial-stand-in.json").read_text())
    found = {c["what"]: c for c in data["checks"]}
    assert found["model identity"]["result"] == "not tried"
    assert "could not be read" in found["model identity"]["detail"]


# --- fixes left from plan 5a ---------------------------------------------------------------

def local_for(base, fast_base=""):
    import local_models
    return local_models.read(
        f"LOCAL_BASE_URL={base}\nLOCAL_CODING_MODEL={CODER}\nLOCAL_FAST_MODEL=maker-b/quick-2b\n"
        f"LOCAL_FAST_BASE_URL={fast_base}\n"
        'LOCAL_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}\n')


def test_one_address_for_both_roles_is_called_the_model_server():
    same = trial.local_names(local_for(ADDRESS))
    assert same[ADDRESS] == "the model server"
    assert same[CODER] == "coding" and same["maker-b/quick-2b"] == "fast"
    apart = trial.local_names(local_for(ADDRESS, "http://fast.example:9000/v1"))
    assert apart[ADDRESS] == "the coding server"
    assert apart["http://fast.example:9000/v1"] == "the fast server"


def test_the_helper_name_has_the_coding_roles_thinking_switch():
    import gateway
    local = local_for(ADDRESS)
    found = trial.thinking(local, gateway.PUBLIC)
    assert found[gateway.HELPER] is False and found[gateway.PUBLIC["coding"]] is False
    # A route that has no gateway names no helper.
    models = {"coding": CODER, "fast": "maker-b/quick-2b"}
    assert gateway.HELPER not in trial.thinking(local, models)


def test_a_log_that_cannot_be_read_gives_limits_not_tried_with_the_helper_in_the_map(
        driver, repo, tmp_path):
    make_task(tmp_path / "tasks", "t1", "solve")
    plan = trial.Plan(expected={CODER: CODER}, names={CODER: "coding"},
                      thinking={CODER: False, "local-helper": False},
                      gateway_log=lambda since: None)
    trial.main(driver, plan, {"PATH": "/usr/bin:/bin"}, which=lambda name: name, root=repo,
               folder=tmp_path / "tasks", warm=no_warm)
    data = json.loads((repo / ".factory" / "reports" / "trial-stand-in.json").read_text())
    found = {c["what"]: c for c in data["checks"]}
    assert found["limits"]["result"] == "not tried"
    assert "log could not be read" in found["limits"]["detail"]


def test_a_git_error_in_set_up_makes_that_task_not_complete_and_the_trial_goes_on(
        driver, repo, tmp_path, monkeypatch):
    tasks = [make_task(tmp_path / "tasks", "bad", "solve"),
             make_task(tmp_path / "tasks", "good", "solve")]
    real = compat_core.prepare
    calls = []

    def prepare(root, work, test_command):
        calls.append(1)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(128, ["git", "clone"], stderr="fatal: no")
        return real(root, work, test_command)
    monkeypatch.setattr(compat_core, "prepare", prepare)
    results = run(driver, tasks, repo)
    assert (results[0].ended, results[0].passed) == (False, False)
    assert results[0].note.startswith("not complete") and "git" in results[0].note
    assert results[1].passed


def test_a_tool_that_changes_files_outside_its_copy_fails_that_task(driver, repo, tmp_path):
    tasks = [make_task(tmp_path / "tasks", "stray", "outside", f"DIR={repo}"),
             make_task(tmp_path / "tasks", "next", "solve")]
    results = run(driver, tasks, repo)
    assert results[0].passed is False and results[0].ended is False
    assert results[0].note == "the tool changed files outside its copy"
    assert (repo / "stray.txt").exists()
    # The tree is dirty now, but only a change made by the task itself counts.
    assert results[1].passed


def test_the_add_function_check_runs_the_test_by_name_not_by_grep(tmp_path):
    folder = FACTORY / "evals" / "trial" / "add-function"
    work = tmp_path / "work"
    shutil.copytree(folder / "start", work)
    (work / "text_tools.py").write_text(
        (work / "text_tools.py").read_text()
        + "\n\ndef word_count(text):\n    return len(text.split())\n")
    start = (work / "test_text_tools.py").read_text()
    good = start.replace("from text_tools import shout",
                         "from text_tools import shout, word_count")
    good = good.replace("\n\nif __name__", (
        "\n    def test_word_count(self):\n"
        "        self.assertEqual(word_count('a b'), 2)\n\n\nif __name__"))

    def score(text):
        (work / "test_text_tools.py").write_text(text)
        return subprocess.run(["sh", str(folder / "check.sh")], cwd=work,
                              capture_output=True, text=True).returncode
    assert score(start + "\n# test_word_count word_count\n") != 0   # the name in a comment
    assert score(good.replace("test_capitals_and_one_mark", "test_other")) != 0
    assert score(good) == 0
    # A good test whose name has neither "word" nor "count" is still found by its call.
    assert score(good.replace("test_word_count", "test_whitespace")) == 0


def test_a_starter_tree_that_cannot_be_read_is_not_tried_never_a_silent_pass(
        driver, repo, tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "_tree", lambda root: None)
    results = run(driver, [make_task(tmp_path / "tasks", "t1", "solve")], repo)
    assert results[0].passed is False
    assert results[0].note == "not complete: the starter's tree could not be read"
    found = trial_checks.multi_step(results)
    assert found[1] == "not tried"


def test_the_guide_says_a_clean_tree_is_the_strong_case():
    guide = (REPO / "docs" / "guides" / "local-models.md").read_text(encoding="utf-8")
    assert "starts from a clean tree" in guide


def test_mask_ignores_case_bare_host_port_and_empty_names():
    names = {"http://gpu-box.lan:8123/v1": "the model server", "Coder-7B": "coding", "": "X"}
    text = "Coder-7B and CODER-7B at gpu-box.lan:8123, host GPU-BOX.LAN, ok"
    said = trial.mask(text, names)
    assert "oder-7" not in said.lower() and "gpu-box" not in said.lower()
    assert "8123" not in said and "X" not in said.replace("XX", "") and said.count("coding") == 2
    assert trial.mask("plain text", {"": "X"}) == "plain text"
