import json
import re
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import cross_check
import eval_cases
import eval_checkers
import reviewers
import validators
from gate_helpers import EVAL_RULE_WHY, eval_tools_in_settings
from make_helpers import makefile_text
from review_helpers import STAND_IN, Tool, answer, on_path

ROOT = Path(__file__).resolve().parents[2]
CARDS = ("scorecard.json", "baseline.json", "scorecard-heldout.json", "baseline-heldout.json")


@pytest.fixture
def root(tmp_path):
    """A copy of the cases and the prompts, so a test never writes into the repository."""
    for part in ("factory/evals/checkers", "factory/validators"):
        shutil.copytree(ROOT / part, tmp_path / part)
    for name in CARDS:
        (tmp_path / "factory" / "evals" / "checkers" / name).unlink(missing_ok=True)
    # The stored scorecard of a reviewer (scorecard-<setup key>.json) is a result too.
    for stored in (tmp_path / "factory" / "evals" / "checkers").glob("scorecard-*.json"):
        stored.unlink()
    return tmp_path


def perfect(root):
    """A made-up model that finds every planted defect and never raises a false alarm."""
    folder = root / "factory" / "evals" / "checkers"
    rules = (folder / "architecture-rules.md").read_text()
    by_text = {eval_cases.case_input(case, rules): case
               for case in eval_cases.load_cases(folder / "cases")}

    def ask(prompt, text):
        name = re.search(r'"validator": "(\w+)"', prompt).group(1)
        case = by_text[text]
        if case.kind == "clean":
            return json.dumps({"validator": name, "verdict": "PASS", "findings": []})
        line = next(line[1:] for line in case.change.splitlines()
                    if line.startswith("+") and not line.startswith("+++") and line[1:].strip())
        return "My report:\n" + json.dumps({"validator": name, "verdict": "FAIL", "findings": [
            {"severity": "high", "file": "x.py", "line": 1, "issue": "planted", "evidence": line}]})
    return ask


def blind(prompt, text):
    name = re.search(r'"validator": "(\w+)"', prompt).group(1)
    return json.dumps({"validator": name, "verdict": "PASS", "findings": []})


def card(root, name="scorecard.json"):
    return json.loads((root / "factory" / "evals" / "checkers" / name).read_text())


def defect_runs(name: str) -> int:
    """Runs on defect cases in the tuning set, 3 repeats: two cases per kind (docs too), three
    for the architecture checker (the reuse rule has a case of its own)."""
    return 9 if name == "architecture" else 6


def defects(name: str) -> str:
    return f"{defect_runs(name)}/{defect_runs(name)}"


def test_the_tuning_set_is_138_rows_and_the_held_out_set_is_30(root):
    folder = root / "factory" / "evals" / "checkers"
    cases = eval_cases.load_cases(folder / "cases")
    loaded = validators.load_all(root / "factory" / "validators")
    prompts = {prompt.name: prompt for prompt in loaded}
    tuning = eval_checkers.build_rows(cases, prompts, "1. A rule.", 3, False)
    held = eval_checkers.build_rows(cases, prompts, "1. A rule.", 3, True)
    assert (len(tuning), len(held)) == (138, 30)
    assert len({row["row_id"] for row in tuning}) == 138
    assert not {row["case"] for row in tuning} & {row["case"] for row in held}
    assert tuning[0]["document"] == tuning[0]["prompt"] + "\n\n" + tuning[0]["input"]


def test_with_no_model_set_it_says_so_and_exits_0(root, capsys):
    assert eval_checkers.main([], environ={}, root=root) == 0
    out = capsys.readouterr().out
    assert "no model is set" in out and "EVAL Framework (optional)" in out
    assert not (root / ".factory" / "eval").exists()
    assert not (root / "factory" / "evals" / "checkers" / "scorecard.json").exists()


class Stub(BaseHTTPRequestHandler):
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append((self.path, self.headers.get("Authorization"), body))
        answer = json.dumps({"choices": [{"message": {"content": "the-answer"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


def test_the_built_in_runner_sends_the_prompt_and_the_case_in_the_openai_chat_format():
    server = HTTPServer(("localhost", 0), Stub)
    threading.Thread(target=server.handle_request, daemon=True).start()
    ask = eval_checkers.endpoint_ask(f"http://localhost:{server.server_port}/v1/", "m1", "k1")
    assert ask("the prompt", "the case") == "the-answer"
    server.server_close()
    path, key, body = Stub.seen[-1]
    assert (path, key, body["model"]) == ("/v1/chat/completions", "Bearer k1", "m1")
    assert body["messages"] == [{"role": "system", "content": "the prompt"},
                                {"role": "user", "content": "the case"}]


def test_a_run_prints_scores_for_five_checkers_and_saves_the_scorecard(root, capsys):
    assert eval_checkers.main([], environ={}, ask=perfect(root), root=root) == 0
    out = capsys.readouterr().out
    for name in validators.NAMES:
        assert re.search(rf"^{name}\s+{defects(name)}\s+0/21\s+0$", out, re.MULTILINE), name
    assert "No baseline yet" in out
    saved = card(root)
    assert (saved["set"], saved["repeats"]) == ("tuning", 3)
    assert set(saved["prompts"]) == set(validators.NAMES)
    assert (root / ".factory" / "eval" / "cases.csv").is_file()


def test_a_weaker_result_shows_a_warning_and_still_exits_0(root, capsys):
    assert eval_checkers.main(["--save-baseline"], environ={}, ask=perfect(root), root=root) == 0
    capsys.readouterr()
    assert eval_checkers.main([], environ={}, ask=blind, root=root) == 0
    out = capsys.readouterr().out
    assert "WARNING: spec: defects caught fell from 6/6 to 0/6" in out
    assert out.count("WARNING:") == 5
    assert card(root, "baseline.json")["scores"]["spec"]["caught"] == 6


def test_a_run_with_another_prompt_folder_is_compared_but_not_saved(root, capsys, tmp_path):
    eval_checkers.main(["--save-baseline"], environ={}, ask=perfect(root), root=root)
    before = card(root)
    other = tmp_path / "weak"
    shutil.copytree(root / "factory" / "validators", other)
    capsys.readouterr()
    assert eval_checkers.main(["--prompts", str(other)], environ={}, ask=blind, root=root) == 0
    assert "WARNING: security: defects caught fell" in capsys.readouterr().out
    assert card(root) == before


def test_the_held_out_set_has_its_own_files(root, capsys):
    assert eval_checkers.main(["--heldout", "--save-baseline"], environ={}, ask=perfect(root),
                              root=root) == 0
    assert re.search(r"^spec\s+3/3\s+0/3\s+0$", capsys.readouterr().out, re.MULTILINE)
    assert card(root, "baseline-heldout.json")["set"] == "heldout"
    assert not (root / "factory" / "evals" / "checkers" / "scorecard.json").exists()


def test_a_runner_command_gets_the_cases_and_writes_the_answers(root, capsys, tmp_path):
    script = tmp_path / "runner.py"
    script.write_text(
        "import csv, json, os\n"
        "rows = list(csv.DictReader(open(os.environ['EVAL_CASES'], newline='')))\n"
        "with open(os.environ['EVAL_ANSWERS'], 'w') as out:\n"
        "    for row in rows:\n"
        "        answer = {'validator': row['checker'], 'verdict': 'PASS', 'findings': []}\n"
        "        line = {'row_id': row['row_id'], 'output': json.dumps(answer)}\n"
        "        out.write(json.dumps(line) + '\\n')\n")
    environ = {"EVAL_RUNNER_CMD": f"{sys.executable} {script}"}
    assert eval_checkers.main([], environ=environ, root=root) == 0
    assert re.search(r"^spec\s+0/6\s+0/21\s+0$", capsys.readouterr().out, re.MULTILINE)
    assert card(root)["runner"] == "command"


def test_a_runner_command_that_fails_gives_no_scores(root, capsys):
    assert eval_checkers.main([], environ={"EVAL_RUNNER_CMD": "exit 3"}, root=root) == 2
    assert "the runner command failed (exit 3)" in capsys.readouterr().err
    assert not (root / "factory" / "evals" / "checkers" / "scorecard.json").exists()


def test_a_call_that_fails_counts_as_invalid_and_the_run_goes_on(root, capsys):
    good = perfect(root)
    calls = {"n": 0}

    def flaky(prompt, text):
        calls["n"] += 1
        if calls["n"] % 10 == 0:
            raise TimeoutError("the endpoint did not answer")
        return good(prompt, text)

    assert eval_checkers.main([], environ={}, ask=flaky, root=root) == 0
    scores = card(root)["scores"]
    assert calls["n"] == 138
    assert sum(entry["invalid"] for entry in scores.values()) == 13   # every tenth of 138


def test_make_eval_checkers_exists_and_the_gate_does_not_call_it():
    makefile = makefile_text()
    assert re.search(r'^eval-checkers:\n\t@.*eval_checkers\.py '
                     r'\$\(if \$\(REVIEWER\),--reviewer "\$\$REVIEWER"\) \$\(EVAL_ARGS\)$',
                     makefile, re.MULTILINE)
    config = (ROOT / ".factory" / "config.env").read_text()
    assert eval_tools_in_settings(config) == [], EVAL_RULE_WHY
    for name in ("LOCAL_LLM_BASE_URL=", "LOCAL_LLM_MODEL=", "LOCAL_LLM_API_KEY=",
                 "LOCAL_LLM_EXTRA_BODY=", "EVAL_RUNNER_CMD=", "EVAL_MODEL_LABEL="):
        assert f"\n{name}\n" in (ROOT / ".env.example").read_text() + "\n", name
    assert ".factory/eval/" in (ROOT / ".gitignore").read_text()


def test_extra_settings_for_the_endpoint_are_sent_with_every_call():
    server = HTTPServer(("localhost", 0), Stub)
    threading.Thread(target=server.handle_request, daemon=True).start()
    extra = '{"chat_template_kwargs": {"enable_thinking": false}, "temperature": 0.2}'
    ask = eval_checkers.endpoint_ask(f"http://localhost:{server.server_port}/v1", "m1", "", extra)
    assert ask("the prompt", "the case") == "the-answer"
    server.server_close()
    _, key, body = Stub.seen[-1]
    assert key == "Bearer none"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert (body["temperature"], body["model"], body["max_tokens"]) == (0.2, "m1", 1500)


def test_extra_settings_that_are_not_a_json_object_stop_the_run_before_any_call(root, capsys):
    environ = {"LOCAL_LLM_BASE_URL": "http://localhost:9/v1", "LOCAL_LLM_MODEL": "m1",
               "LOCAL_LLM_EXTRA_BODY": "enable_thinking=false"}
    assert eval_checkers.main([], environ=environ, root=root) == 2
    assert "LOCAL_LLM_EXTRA_BODY" in capsys.readouterr().err
    assert not (root / "factory" / "evals" / "checkers" / "scorecard.json").exists()


def test_each_set_keeps_its_own_answer_files(root):
    eval_dir = root / ".factory" / "eval"
    assert eval_checkers.main([], environ={}, ask=perfect(root), root=root) == 0
    tuning = (eval_dir / "answers-tuning.jsonl").read_text()
    assert tuning.count("\n") == 138
    assert eval_checkers.main(["--heldout"], environ={}, ask=perfect(root), root=root) == 0
    assert (eval_dir / "answers-tuning.jsonl").read_text() == tuning     # left in place
    assert (eval_dir / "answers-heldout.jsonl").read_text().count("\n") == 30


def test_a_runner_command_names_its_answer_file_by_set_and_old_side_files_go(root, tmp_path):
    eval_dir = root / ".factory" / "eval"
    eval_dir.mkdir(parents=True)
    stale = eval_dir / "answers-tuning.models.jsonl"
    stale.write_text("old\n")
    script = tmp_path / "runner.py"
    script.write_text("import os\nopen(os.environ['EVAL_ANSWERS'], 'w').close()\n"
                      "open(os.environ['EVAL_ANSWERS'] + '.seen', 'w').close()\n")
    environ = {"EVAL_RUNNER_CMD": f"{sys.executable} {script}"}
    assert eval_checkers.main([], environ=environ, root=root) == 0
    assert (eval_dir / "answers-tuning.jsonl.seen").exists()
    assert not stale.exists()


# --- the same cases through a reviewer's driver (make eval-checkers REVIEWER=<setup key>) ------

@pytest.fixture
def reviewing(root):
    """The copy also holds the list of setups and stand-in drivers. No AI tool is started."""
    tools = root / "factory" / "ai-tools"
    tools.mkdir()
    shutil.copyfile(ROOT / "factory" / "ai-tools" / "setups.yaml", tools / "setups.yaml")
    for name in reviewers.FILES.values():
        (tools / name).parent.mkdir(exist_ok=True)
        (tools / name).write_text(STAND_IN)
    (root / ".factory").mkdir(exist_ok=True)
    (root / ".factory" / "config.env").write_text("")
    return root


class Careful(Tool):
    """A made-up reviewer that finds every planted defect: it quotes the first added line of
    every change that is not one of the clean cases."""

    def __init__(self, root, **kwargs):
        super().__init__(**kwargs)
        cases = eval_cases.load_cases(root / "factory" / "evals" / "checkers" / "cases")
        self.kinds = {case.change: case.kind for case in cases}

    def __call__(self, argv, cwd, env, limit):
        if argv[:3] != ["stand-in", "login", "status"]:
            change = (Path(cwd) / "change.diff").read_text()
            if self.kinds[change] != "clean":
                line = next(line[1:] for line in change.splitlines() if line.startswith("+")
                            and not line.startswith("+++") and line[1:].strip())
                self.answers[argv[2]] = [answer(argv[2], "FAIL", [
                    {"severity": "high", "file": "x.py", "line": 1, "issue": "planted",
                     "evidence": line}])]
        return super().__call__(argv, cwd, env, limit)


def never(text):
    raise AssertionError("no question is asked here")


def wanted_files(checker, files):
    """The files a real review gives each checker: the docs checker gets docs.md only when the
    case has docs."""
    if checker == "architecture":
        return ["change.diff", "rules.md"]
    if checker == "docs":
        return ["change.diff", "docs.md"] if "docs.md" in files else ["change.diff"]
    return ["change.diff", "spec.md"]


def review(root, tool, *args, reply=never, terminal=True, which=on_path):
    return eval_checkers.main(["--reviewer", "codex", *args], environ={}, root=root, start=tool,
                              which=which, reply=reply, terminal=terminal)


def test_a_reviewer_run_asks_through_the_driver_with_the_files_of_a_real_review(reviewing,
                                                                               capsys):
    tool = Tool()
    assert review(reviewing, tool, "--yes") == 0
    assert len(tool.calls) == 138
    prompts = {prompt.name: prompt for prompt in validators.load_all(reviewing / "factory"
                                                                    / "validators")}
    for call in tool.calls:
        checker = call["checker"]
        assert call["prompt"] == (prompts[checker].body.rstrip() + "\n\n"
                                  + cross_check.MESSAGES[checker] + "\n")
        assert sorted(call["files"]) == wanted_files(checker, call["files"])
        assert not call["work"].exists() and reviewing not in call["work"].parents
    out = capsys.readouterr().out
    assert "runner reviewer, model Codex, frontier model (`codex`)" in out
    for name in validators.NAMES:
        assert re.search(rf"^{name}\s+0/{defect_runs(name)}\s+0/21\s+0$", out, re.MULTILINE), name


def test_the_scorecard_still_starts_the_reviewer_in_a_folder_that_holds_only_the_material(
        reviewing, capsys):
    (reviewing / "tracked.txt").write_text("a file of the repository\n")
    tool = Tool()
    assert review(reviewing, tool, "--yes") == 0
    assert len({call["work"] for call in tool.calls}) == 138     # a new folder for each case
    for call in tool.calls:
        wanted = wanted_files(call["checker"], call["files"])
        assert call["top"] == wanted and call["copy"] == {} and call["links"] == {}
        assert "copy of the repository" not in call["prompt"]
        assert "second-review-material" not in call["prompt"]


def test_a_reviewer_that_finds_every_planted_defect_gets_the_full_score(reviewing, capsys):
    assert review(reviewing, Careful(reviewing), "--yes") == 0
    out = capsys.readouterr().out
    for name in validators.NAMES:
        assert re.search(rf"^{name}\s+{defects(name)}\s+0/21\s+0$", out, re.MULTILINE), name


def test_the_result_is_stored_per_reviewer_and_stands_beside_the_first(reviewing, capsys):
    assert eval_checkers.main(["--save-baseline"], environ={}, ask=perfect(reviewing),
                              root=reviewing) == 0
    first = (reviewing / "factory" / "evals" / "checkers" / "scorecard.json").read_bytes()
    capsys.readouterr()
    assert review(reviewing, Tool(), "--yes") == 0
    out = capsys.readouterr().out
    saved = card(reviewing, "scorecard-codex.json")
    assert (saved["runner"], saved["reviewer"], saved["set"]) == ("reviewer", "codex", "tuning")
    assert saved["scores"]["spec"]["caught"] == 0
    folder = reviewing / "factory" / "evals" / "checkers"
    assert (folder / "scorecard.json").read_bytes() == first        # the first one is not touched
    assert card(reviewing, "baseline.json")["scores"]["spec"]["caught"] == 6
    assert "WARNING" not in out                 # the baseline is the first reviewer's, not this one
    assert "Stored: factory/evals/checkers/scorecard-codex.json" in out
    assert "Beside it, the scorecard that is stored for the first reviewer" in out
    assert out.count("Checker tests: tuning set") == 2
    assert re.search(r"^spec\s+6/6\s+0/21\s+0$", out, re.MULTILINE)


def test_the_held_out_set_of_a_reviewer_has_its_own_file(reviewing, capsys):
    assert review(reviewing, Tool(), "--yes", "--heldout") == 0
    assert card(reviewing, "scorecard-codex-heldout.json")["set"] == "heldout"
    assert not (reviewing / "factory" / "evals" / "checkers" / "scorecard-codex.json").exists()


def test_before_a_real_run_it_says_how_many_runs_and_asks_yes_or_no(reviewing, capsys):
    asked = []

    def no(text):
        asked.append(text)
        return "n"

    tool = Tool()
    assert review(reviewing, tool, reply=no) == 0
    captured = capsys.readouterr()
    assert tool.calls == [] and len(asked) == 1 and "[y/n, Enter = n]" in asked[0]
    assert "138 runs of `codex` (Codex)" in captured.out
    assert "not known before the run" in captured.out and "Nothing was run." in captured.out
    assert not (reviewing / "factory" / "evals" / "checkers" / "scorecard-codex.json").exists()
    assert review(reviewing, tool, reply=lambda text: " Yes ") == 0
    assert len(tool.calls) == 138


def test_an_empty_reply_means_no(reviewing, capsys):
    tool = Tool()
    assert review(reviewing, tool, reply=lambda text: "") == 0
    assert tool.calls == []


def test_with_no_terminal_it_runs_only_with_yes(reviewing, capsys):
    tool = Tool()
    assert review(reviewing, tool, terminal=False) == 1
    assert tool.calls == [] and "--yes" in capsys.readouterr().err
    assert review(reviewing, tool, "--yes", "--repeats", "1", terminal=False) == 0
    assert len(tool.calls) == 46


def test_a_reviewer_that_cannot_run_is_told_before_any_question(reviewing, capsys):
    assert eval_checkers.main(["--reviewer", "no-such-setup", "--yes"], environ={},
                              root=reviewing, start=Tool(), which=on_path) == 2
    assert "is not a setup" in capsys.readouterr().err
    assert eval_checkers.main(["--reviewer", "opencode", "--yes"], environ={},
                              root=reviewing, start=Tool(), which=on_path) == 2
    assert "has no reviewer driver" in capsys.readouterr().err
    tool = Tool()
    assert review(reviewing, tool, "--yes", which=lambda name: None) == 1
    assert "./install.sh --setup codex" in capsys.readouterr().err
    assert review(reviewing, Tool(signed_in=False), "--yes") == 1
    assert "Sign in first: stand-in login" in capsys.readouterr().err
    assert tool.calls == []


def test_the_cases_are_made_up_so_a_project_that_keeps_its_code_in_house_may_run_them(
        reviewing, capsys):
    (reviewing / ".factory" / "config.env").write_text("CODE_MAY_LEAVE=no\n")
    tool = Tool()
    assert review(reviewing, tool, "--yes", "--repeats", "1") == 0
    assert len(tool.calls) == 46


def test_the_model_setting_of_the_slot_is_used_when_the_slot_names_this_reviewer(reviewing,
                                                                                capsys):
    config = reviewing / ".factory" / "config.env"
    config.write_text("SECOND_REVIEWER=codex\nSECOND_REVIEWER_MODEL=marker-model\n")
    assert review(reviewing, Tool(), "--yes", "--repeats", "1") == 0
    assert "model Codex, frontier model, marker-model (`codex`)" in capsys.readouterr().out
    config.write_text("SECOND_REVIEWER=claude-code\nSECOND_REVIEWER_MODEL=marker-model\n")
    assert review(reviewing, Tool(), "--yes", "--repeats", "1") == 0
    assert "model Codex, frontier model (`codex`)" in capsys.readouterr().out


def test_a_reviewer_run_cannot_be_stored_as_the_baseline(reviewing, capsys):
    tool = Tool()
    assert review(reviewing, tool, "--yes", "--save-baseline") == 2
    assert tool.calls == [] and "--save-baseline" in capsys.readouterr().err


def test_a_reviewer_that_is_silent_from_the_start_is_stopped_after_three_questions(reviewing,
                                                                                  capsys):
    dead = reviewers.Done(1, "", "not signed in")
    tool = Tool(spec=[dead] * 9, security=[dead] * 9, test=[dead] * 9, architecture=[dead] * 9)
    assert review(reviewing, tool, "--yes") == 1
    err = capsys.readouterr().err
    assert len(tool.calls) == 3 and "gave no answer 3 times in a row" in err
    assert "stand-in login" in err
    assert not (reviewing / "factory" / "evals" / "checkers" / "scorecard-codex.json").exists()


def test_one_call_that_fails_later_counts_as_invalid_and_the_run_goes_on(reviewing, capsys):
    late = reviewers.Done(None, "", "")             # it did not end in time
    tool = Tool(security=[answer("security"), late, "not json at all"])
    assert review(reviewing, tool, "--yes") == 0
    assert len(tool.calls) == 138
    assert card(reviewing, "scorecard-codex.json")["scores"]["security"]["invalid"] == 2


def test_a_reviewer_run_writes_no_report_and_no_log_line(reviewing, capsys):
    assert review(reviewing, Tool(), "--yes", "--repeats", "1") == 0
    assert not (reviewing / ".factory" / "reports").exists()
    assert not (reviewing / ".factory" / "log").exists()
