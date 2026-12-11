"""`./factory-setup`: the optional CI runner stage. Every `gh` call is answered by a stand-in;
no runner is installed or registered."""
import json
from pathlib import Path

from setup import github_steps as gs
from setup import main as setup_main
from setup.new_project_path import answers
from setup.runner_step import DEFAULT_LINE, runner_stage
from setup.stages import Context, run_stages
from setup.summary import NOT_YET, summary_lines

from setup_fakes import FakeRun, ScriptedAsk, make_starter

REPO = "demo-org/demo"
RUNNERS = ("gh", "api", f"repos/{REPO}/actions/runners")
ONLINE = json.dumps({"runners": [{"name": "ci-1", "status": "online",
                                  "labels": [{"name": "self-hosted"}, {"name": "Linux"}]}]})
OFFLINE = json.dumps({"runners": [{"name": "ci-1", "status": "offline",
                                   "labels": [{"name": "self-hosted"}]}]})
NONE = json.dumps({"runners": []})
TOKEN_LIKE = ("github_pat_", "ghp_", "gho_", "ghs_", "--token")


def stage():
    """The stage that asks: ./factory-setup --add runner (#404: --new takes the default)."""
    return runner_stage()


def test_the_new_project_path_takes_github_runners_without_a_question(tmp_path):
    ask = ScriptedAsk([])
    lines: list[str] = []
    new_path = next(one for one in gs.github_stages() if one.title == "CI runner")
    ctx = context(tmp_path, ask, FakeRun(), lines)
    assert run_stages(ctx, [new_path]) == 0
    ask.finished()
    assert DEFAULT_LINE in lines and answers(ctx)["ci_runner"] == "github"
    assert "./factory-setup --add runner" in DEFAULT_LINE


def context(tmp_path: Path, ask, run, lines=None, visibility="private") -> Context:
    root = make_starter(tmp_path)
    return Context(root=root, ask=ask, run=run, say=(lines if lines is not None else []).append,
                   values={"repo": REPO, "visibility": visibility}, log=tmp_path / "setup.log")


def commands(run: FakeRun) -> list[str]:
    return [" ".join(call["command"]) for call in run.calls]


def test_the_stage_comes_after_the_labels_stage():
    titles = [one.title for one in gs.github_stages()]
    assert titles.index("CI runner") == titles.index("Labels") + 1


def test_no_keeps_github_runners_and_sets_no_variable(tmp_path):
    ask = ScriptedAsk([False])
    run = FakeRun()
    ctx = context(tmp_path, ask, run)
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    assert answers(ctx)["ci_runner"] == "github"
    assert not any("variable" in words or "runners" in words for words in commands(run))
    q = ask.questions[0]
    assert "machine of your own" in q and "trust" in q


def test_yes_with_an_online_runner_sets_the_variable_for_the_repo(tmp_path):
    ask = ScriptedAsk([True])
    run = FakeRun({RUNNERS: (0, ONLINE), ("gh", "variable", "set"): (0, "")})
    ctx = context(tmp_path, ask, run)
    assert run_stages(ctx, [stage()]) == 0
    ask.finished()
    assert answers(ctx)["ci_runner"] == "self-hosted"
    assert f"gh variable set CI_RUNNER --body self-hosted --repo {REPO}" in commands(run)


def test_yes_with_no_runner_prints_steps_and_waits(tmp_path):
    ask = ScriptedAsk([True, False])
    run = FakeRun({RUNNERS: (0, NONE)})
    lines: list[str] = []
    ctx = context(tmp_path, ask, run, lines)
    assert run_stages(ctx, [stage()]) == 1
    ask.finished()
    text = "\n".join(lines)
    assert "Settings" in text and "New self-hosted runner" in text
    assert "docs/guides/ci-runner.md" in text
    assert "Run ./factory-setup again when the runner is online, or answer No to keep " \
        "GitHub's runners." in text
    assert "Is the runner online now?" in ask.questions[1]
    assert not any("variable set" in words for words in commands(run))


def test_an_offline_runner_does_not_count(tmp_path):
    run = FakeRun({RUNNERS: (0, OFFLINE)})
    assert run_stages(context(tmp_path, ScriptedAsk([True, False]), run), [stage()]) == 1


def test_online_after_the_steps_checks_again(tmp_path):
    ask = ScriptedAsk([True, True])
    run = FakeRun({RUNNERS: [(0, NONE), (0, ONLINE)], ("gh", "variable", "set"): (0, "")})
    assert run_stages(context(tmp_path, ask, run), [stage()]) == 0
    assert commands(run).count(" ".join(RUNNERS)) == 2
    assert any(w.startswith("gh variable set CI_RUNNER") for w in commands(run))


def test_a_second_run_asks_nothing_for_either_answer(tmp_path):
    ctx = context(tmp_path, ScriptedAsk([False]), FakeRun())
    assert run_stages(ctx, [stage()]) == 0
    again = Context(**{**ctx.__dict__, "ask": ScriptedAsk([]), "run": FakeRun(),
                       "say": [].append, "values": {"repo": REPO}})
    assert run_stages(again, [stage()]) == 0
    assert not any(c["command"][0] == "gh" for c in again.run.calls)
    assert again.values["ci_runner"] == "github"

    run = FakeRun({RUNNERS: (0, ONLINE), ("gh", "variable", "set"): (0, "")})
    ctx = context(tmp_path / "b", ScriptedAsk([True]), run)
    assert run_stages(ctx, [stage()]) == 0
    check = FakeRun({("gh", "variable", "get", "CI_RUNNER", "--repo", REPO):
                     (0, "self-hosted\n")})
    ask = ScriptedAsk([])
    again = Context(**{**ctx.__dict__, "ask": ask, "run": check, "values": {"repo": REPO}})
    assert run_stages(again, [stage()]) == 0
    ask.finished()
    assert again.values["ci_runner"] == "self-hosted"


def test_a_failed_runner_list_stops_plainly(tmp_path):
    run = FakeRun({RUNNERS: (1, "HTTP 403\n")})
    lines: list[str] = []
    assert run_stages(context(tmp_path, ScriptedAsk([True]), run, lines), [stage()]) == 2
    assert any(line.startswith("Stopped:") for line in lines)


def test_no_command_or_line_holds_a_token(tmp_path):
    run = FakeRun({RUNNERS: (0, NONE)})
    lines: list[str] = []
    run_stages(context(tmp_path, ScriptedAsk([True, False]), run, lines), [stage()])
    for text in commands(run) + lines:
        assert not any(mark in text for mark in TOKEN_LIKE)
    online = FakeRun({RUNNERS: (0, ONLINE), ("gh", "variable", "set"): (0, "")})
    run_stages(context(tmp_path / "o", ScriptedAsk([True]), online), [stage()])
    assert any("variable set" in words for words in commands(online))
    for one in (run, online):
        words = " ".join(commands(one))
        assert "sudo" not in words and "config.sh" not in words
        assert not any(call["command"][0] == "sh" for call in one.calls)
        assert not any(mark in words for mark in TOKEN_LIKE)


BASE = {"name": "demo", "repo": REPO, "issue": "1", "step": "P12-S1",
        "owner_type": "Organization"}


def test_summary_for_both_answers():
    own = "\n".join(summary_lines({**BASE, "ci_runner": "self-hosted"}))
    done, not_yet = own.split("Waiting for you:")[0], own.split(NOT_YET)[1]
    assert "its first CI run, on your own runner (CI_RUNNER), passed." in done
    assert "CI runner:" not in not_yet
    for values in ({**BASE, "ci_runner": "github"}, BASE):
        text = "\n".join(summary_lines(values))
        assert "on your own runner" not in text
        assert "CI runner: GitHub's (./factory-setup --add runner for your own)" in text.split(
            NOT_YET)[1]


def test_add_runner_runs_only_this_stage(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(setup_main, "run_stages",
                        lambda ctx, stages: seen.append([s.title for s in stages]) or 0)
    assert setup_main.main(["--add", "runner"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert seen == [["CI runner"]]


def test_waiting_then_no_on_the_rerun_keeps_github(tmp_path):
    ctx = context(tmp_path, ScriptedAsk([True, False]), FakeRun({RUNNERS: (0, NONE)}))
    assert run_stages(ctx, [stage()]) == 1
    assert answers(ctx)["ci_runner"] == "self-hosted"
    run = FakeRun({("gh", "variable", "get", "CI_RUNNER", "--repo", REPO): (1, "not found\n")})
    ask = ScriptedAsk([False])
    again = Context(**{**ctx.__dict__, "ask": ask, "run": run})
    assert run_stages(again, [stage()]) == 0
    ask.finished()
    assert "Keep waiting for your runner?" in ask.questions[0]
    assert answers(again)["ci_runner"] == "github"
    assert not any("variable set" in words for words in commands(run))


def test_waiting_then_yes_on_the_rerun_checks_again(tmp_path):
    ctx = context(tmp_path, ScriptedAsk([True, False]), FakeRun({RUNNERS: (0, NONE)}))
    assert run_stages(ctx, [stage()]) == 1
    run = FakeRun({("gh", "variable", "get"): (1, ""), RUNNERS: (0, ONLINE),
                   ("gh", "variable", "set"): (0, "")})
    again = Context(**{**ctx.__dict__, "ask": ScriptedAsk([True]), "run": run})
    assert run_stages(again, [stage()]) == 0
    assert any(w.startswith("gh variable set CI_RUNNER") for w in commands(run))


def test_a_public_repository_never_gets_a_runner(tmp_path):
    run = FakeRun()
    lines: list[str] = []
    ctx = context(tmp_path, ScriptedAsk([]), run, lines, visibility="public")
    assert run_stages(ctx, [stage()]) == 0
    assert answers(ctx)["ci_runner"] == "github"
    assert not any("variable" in words or "runners" in words for words in commands(run))
    assert any("public repository" in line and "strangers" in line for line in lines)


def test_a_private_repository_is_asked(tmp_path):
    ask = ScriptedAsk([False])
    assert run_stages(context(tmp_path, ask, FakeRun(), visibility="private"), [stage()]) == 0
    ask.finished()


def test_an_unknown_visibility_is_read_for_add_runner(tmp_path):
    run = FakeRun({("gh", "api", f"repos/{REPO}", "-q", ".visibility"): (0, "PUBLIC\n")})
    ctx = context(tmp_path, ScriptedAsk([]), run)
    del ctx.values["visibility"]
    assert run_stages(ctx, [stage()]) == 0
    assert answers(ctx)["ci_runner"] == "github"
