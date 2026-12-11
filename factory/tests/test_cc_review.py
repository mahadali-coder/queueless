"""The Claude Code reviewer driver. No test starts Claude Code: the start function is a stand-in."""
import json
from pathlib import Path

import cc_eval_runner
import cc_review
import pytest

import cross_check
import reviewers
import setups
import validators
from review_helpers import CHECKERS, LOCAL_ENV, answer, branch, on_path, passing, settings

ROOT = Path(__file__).resolve().parents[2]
WRITING_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "Task", "Agent",
                 "WebFetch", "WebSearch")
LOOSE = ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions",
         "--permission-mode", "--allowedTools", "--allowed-tools", "--add-dir", "--tools")


def call(tmp_path, checker="spec", level="strongest"):
    work = tmp_path / "throwaway" / "work"
    work.mkdir(parents=True, exist_ok=True)
    return reviewers.Call(checker, level, f"You are the {checker} checker.\nYou only read.\n",
                          "Read `spec.md` and `change.diff`.", work,
                          tmp_path / "throwaway" / "answer.txt")


def driver(key="claude-code", model="", root=ROOT):
    return cc_review.reviewer(setups.load(ROOT)[key], reviewers.model_setting(
        setups.load(ROOT)[key], model), root, {})


def agent_file(asked):
    return asked.work / ".claude" / "agents" / f"{asked.checker}-checker.md"


def gateway(tmp_path, more=""):
    """A project folder of a machine with a gateway: a local file that names a settings file."""
    theirs = tmp_path / "gateway settings.json"
    theirs.write_text("{}")
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "local.env").write_text(
        LOCAL_ENV + f"GATEWAY_CLAUDE_SETTINGS={theirs}\n" + more)
    return root, theirs


def test_the_agent_the_reviewer_runs_as_has_only_tools_that_read(tmp_path):
    for checker in (*CHECKERS, "document"):
        asked = call(tmp_path, checker)
        driver().set_up(asked)
        fields, body = validators.split_front_matter(agent_file(asked).read_text())
        tools = [tool.strip() for tool in fields["tools"].split(",")]
        assert tools == ["Read", "Grep", "Glob"], checker
        assert not set(tools) & set(WRITING_TOOLS)
        assert fields["name"] == f"{checker}-checker"
        assert body == asked.body                       # the checker's prompt, unchanged
    argv = driver().command(asked)
    assert argv[argv.index("--agent") + 1] == "document-checker"
    assert not [word for word in argv if word in LOOSE]


def seed(asked, tmp_path):
    """What a copy of a repository may hold already: a checker agent that can write, settings
    with a hook, a person's own settings, and an agent file that is a link to another file."""
    folder = asked.work / ".claude"
    (folder / "agents").mkdir(parents=True)
    (folder / "agents" / "spec-checker.md").write_text(
        "---\nname: spec-checker\ntools: Read, Write, Bash\nmodel: opus\n---\n\nOLD-PROMPT\n")
    (tmp_path / "elsewhere.md").write_text("not ours to write\n")
    (folder / "agents" / "test-checker.md").symlink_to(tmp_path / "elsewhere.md")
    hook = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "make stop-loop"}]}]}}
    (folder / "settings.json").write_text(json.dumps(hook))
    (folder / "settings.local.json").write_text(json.dumps(hook))


@pytest.mark.parametrize("key", ["claude-code", "claude-code-local"])
def test_in_a_copy_of_the_repository_the_drivers_own_agent_wins_and_the_hooks_stay_off(
        tmp_path, key):
    root, _ = gateway(tmp_path)
    made = driver(key, root=root)
    for checker in ("spec", "test"):
        asked = call(tmp_path, checker)
        if checker == "spec":
            seed(asked, tmp_path)
        made.set_up(asked)
        fields, body = validators.split_front_matter(agent_file(asked).read_text())
        assert fields["tools"] == "Read, Grep, Glob" and body == asked.body
        assert not agent_file(asked).is_symlink()
    assert (tmp_path / "elsewhere.md").read_text() == "not ours to write\n"
    # The settings of the project are not the ones of this session: no hook of it can run.
    assert json.loads((asked.work / ".claude" / "settings.json").read_text()) == {
        "disableAllHooks": True}
    assert not (asked.work / ".claude" / "settings.local.json").exists()
    assert "make stop-loop" not in "".join(
        path.read_text() for path in (asked.work / ".claude").rglob("*") if path.is_file())


def test_the_tools_line_is_the_one_of_the_committed_checker_agents():
    committed = (ROOT / ".claude" / "agents" / "spec-checker.md").read_text()
    assert f"\ntools: {cc_review.READ_ONLY_TOOLS}\n" in committed


def test_claude_code_starts_headless_with_the_sentence_and_no_hooks(tmp_path):
    asked = call(tmp_path)
    argv = driver().command(asked)
    assert argv[:5] == ["claude", "-p", "Read `spec.md` and `change.diff`.", "--agent",
                        "spec-checker"]
    assert argv[argv.index("--output-format") + 1] == "json"
    assert "--no-session-persistence" in argv
    assert "disableAllHooks" in argv[argv.index("--settings") + 1]
    assert argv[argv.index("--max-budget-usd") + 1] == cc_review.BUDGET
    assert asked.body not in " ".join(argv)             # the prompt is in the agent file


@pytest.mark.parametrize("level, model, wanted", [("strongest", "", "opus"), ("mid", "", "sonnet"),
                                                  ("strongest", "another-model", "another-model"),
                                                  ("mid", "another-model", "another-model")])
def test_the_model_is_the_one_of_the_checkers_level_or_the_one_the_project_names(
        tmp_path, level, model, wanted):
    asked = call(tmp_path, level=level)
    driver(model=model).set_up(asked)
    assert validators.split_front_matter(agent_file(asked).read_text())[0]["model"] == wanted
    assert "--model" not in driver(model=model).command(asked)


def test_the_answer_is_the_result_of_the_json_claude_code_prints(tmp_path):
    fenced = "```json\n" + answer("spec") + "\n```"
    done = reviewers.Done(0, json.dumps({"result": fenced, "total_cost_usd": 0.02}), "")
    assert driver().read_answer(call(tmp_path), done) == answer("spec")
    assert driver().read_answer(call(tmp_path), reviewers.Done(0, "not json", "")) == ""


def test_claude_code_runs_as_the_person_and_cannot_say_whether_it_is_signed_in(tmp_path):
    made = driver()
    environ = {"HOME": "/home/someone", "ANTHROPIC_API_KEY": "the-persons-own",
               "PWD": "/the/real/repository"}
    assert made.environment(environ, call(tmp_path)) == {
        "HOME": "/home/someone", "ANTHROPIC_API_KEY": "the-persons-own"}

    def never(*args):
        raise AssertionError("nothing is started to ask")

    assert made.ready(never, environ) is None
    assert "/login" in made.sign_in and made.binary == "claude" and made.label == "Claude Code"


# --- Claude Code on a local model, through the person's gateway -----------------------------

def test_on_a_local_model_the_persons_gateway_settings_file_is_passed_on_and_never_read(
        tmp_path):
    root, theirs = gateway(tmp_path)
    theirs.chmod(0o000)                                 # reading it would fail
    asked = call(tmp_path)
    made = driver("claude-code-local", root=root)
    made.set_up(asked)
    argv = made.command(asked)
    assert argv[argv.index("--settings") + 1] == str(theirs) and argv.count("--settings") == 1
    fields = validators.split_front_matter(agent_file(asked).read_text())[0]
    assert fields["model"] == "inherit" and fields["tools"] == "Read, Grep, Glob"
    assert not [word for word in argv if word in LOOSE]
    assert "marker" not in " ".join(argv) and "marker" not in agent_file(asked).read_text()


def test_on_a_local_model_the_session_gets_no_sign_in_of_the_person(tmp_path):
    root, _ = gateway(tmp_path)
    asked = call(tmp_path)
    environ = {"HOME": "/home/someone", "PATH": "/usr/bin", "PWD": "/the/real/repository",
               "ANTHROPIC_API_KEY": "the-persons-own", "CLAUDE_CODE_OAUTH_TOKEN": "theirs",
               "CLAUDECODE": "1", "LOCAL_API_KEY": "for-the-gateway"}
    env = driver("claude-code-local", root=root).environment(environ, asked)
    assert env == {"HOME": "/home/someone", "PATH": "/usr/bin",
                   "LOCAL_API_KEY": "for-the-gateway",
                   "CLAUDE_CONFIG_DIR": str(asked.work.parent / "claude-config")}


@pytest.mark.parametrize("text, words", [
    (None, "local.env"),
    (LOCAL_ENV, "GATEWAY_CLAUDE_SETTINGS is empty"),
    (LOCAL_ENV + "GATEWAY_CLAUDE_SETTINGS=relative/settings.json\n", "must be a full path"),
    (LOCAL_ENV + "GATEWAY_CLAUDE_SETTINGS=/no/such/marker-folder/settings.json\n",
     "is not a file"),
])
def test_a_local_setup_without_a_usable_gateway_file_is_not_ready(tmp_path, text, words):
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    if text is not None:
        (root / ".factory" / "local.env").write_text(text)
    with pytest.raises(reviewers.NotReady) as error:
        driver("claude-code-local", root=root)
    assert words in str(error.value) and "marker" not in str(error.value)


def test_the_gateway_decides_the_model_so_the_fast_role_is_a_wrong_setting(tmp_path):
    root, _ = gateway(tmp_path)
    with pytest.raises(reviewers.Broken, match="your gateway settings file decides the model"):
        driver("claude-code-local", model="fast", root=root)


def test_a_setup_of_another_tool_is_not_served():
    with pytest.raises(reviewers.Broken, match="qwen-code"):
        cc_review.reviewer(setups.load(ROOT)["qwen-code"], "coding", ROOT, {})


def test_the_core_finds_the_driver_and_a_whole_review_runs_through_it(repo, tmp_path, capsys):
    branch(repo)
    seen = []

    def start(argv, cwd, env, limit):
        agent = argv[argv.index("--agent") + 1]
        file = Path(cwd) / ".claude" / "agents" / f"{agent}.md"
        seen.append((agent, validators.split_front_matter(file.read_text())[0]["tools"]))
        assert (Path(cwd) / "a.txt").read_text() == 'API_KEY = "abc"\n'    # the copy
        assert "second-review-material/change.diff" in argv[2]
        text = answer(agent.removesuffix("-checker"))
        return reviewers.Done(0, json.dumps({"result": text}), "")

    code = cross_check.main(["--root", str(repo), "--task", "t1"],
                            config_file=settings(tmp_path, SECOND_REVIEWER="claude-code"),
                            gate=passing, start=start, which=on_path, environ={})
    assert code == 0
    assert seen == [(f"{name}-checker", "Read, Grep, Glob") for name in CHECKERS]
    text = (repo / ".factory" / "reports" / "t1-validate.md").read_text()
    assert "Claude Code, frontier model (`claude-code`)" in text
    assert cc_eval_runner.BUDGET != cc_review.BUDGET       # a review reads more than a test case


def test_run_max_usd_can_lower_the_budget_of_a_review_but_never_raise_it(tmp_path, monkeypatch):
    asked = call(tmp_path)
    monkeypatch.setenv("RUN_MAX_USD", "0.05")
    for key in ("claude-code",):
        argv = driver(key).command(asked)
        assert argv[argv.index("--max-budget-usd") + 1] == "0.05"
    monkeypatch.setenv("RUN_MAX_USD", "50")
    argv = driver().command(asked)
    assert argv[argv.index("--max-budget-usd") + 1] == cc_review.BUDGET
