"""The model `make next` starts Claude Code on (issue #365): the router for the spec step,
NEXT_MODEL (else T4) for the build, a local role through the gateway of the main checkout."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from queue_rules import Verdict

import gateway
import local_models
import next_model
import next_task
import start_work

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "factory" / "profiles"


def project(tmp_path: Path, profile: str = "frontier", extra: str = "", local: str | None = None,
            gateway_up: bool = False) -> Path:
    """A main checkout whose config.env holds a profile's lines, as `make models` writes them."""
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    text = (PROFILES / f"{profile}.env").read_text() + f"\nMODEL_PROFILE={profile}\n" + extra
    (root / ".factory" / "config.env").write_text(text)
    if local is not None:
        (root / ".factory" / "local.env").write_text(local)
    if gateway_up:
        (root / ".factory" / "gateway").mkdir()
        (root / ".factory" / "gateway" / "claude-settings.json").write_text("{}")
    return root


def frontier_with(tmp_path: Path, next_line: str, **kw) -> Path:
    """The frontier profile with its NEXT_MODEL line set to `next_line`."""
    root = project(tmp_path, **kw)
    path = root / ".factory" / "config.env"
    path.write_text(path.read_text().replace("\nNEXT_MODEL=\n", f"\nNEXT_MODEL={next_line}\n"))
    return root


def test_the_gateway_settings_file_is_the_gateways():
    assert set(gateway.PUBLIC) == set(local_models.ROLES)
    assert str(next_model.GATEWAY_SETTINGS) == f"{gateway.STATE}/{gateway.SETTINGS}"


def test_frontier_spec_runs_on_opus_at_t4(tmp_path):
    choice = next_model.choose("spec", project(tmp_path), {})
    assert choice.args == ["--model", "opus"]
    assert choice.why == "model: opus (T4, profile frontier)"
    assert choice.problem is None


def test_frontier_build_with_empty_next_model_is_t4(tmp_path):
    choice = next_model.choose("build", project(tmp_path), {})
    assert (choice.model, choice.args) == ("opus", ["--model", "opus"])
    assert choice.why == "model: opus (T4, profile frontier)"


def test_a_level_effort_is_passed_as_the_router_passes_it(tmp_path):
    root = project(tmp_path)
    path = root / ".factory" / "config.env"
    path.write_text(path.read_text().replace("ROUTE_T4_EFFORT=\n", "ROUTE_T4_EFFORT=high\n"))
    assert next_model.choose("spec", root, {}).args == ["--model", "opus", "--effort", "high"]
    assert next_model.choose("build", root, {}).args == ["--model", "opus", "--effort", "high"]


def test_open_weight_spec_runs_on_coding_through_the_gateway(tmp_path):
    root = project(tmp_path, "local", gateway_up=True)
    choice = next_model.choose("spec", root, {})
    settings = root / ".factory" / "gateway" / "claude-settings.json"
    assert choice.args == ["--settings", str(settings), "--model", "local-coding"]
    assert choice.why == "model: coding (T2, profile local)"
    assert choice.problem is None


def test_a_local_role_without_the_gateway_is_a_problem(tmp_path):
    choice = next_model.choose("build", project(tmp_path, "hybrid"), {})
    assert choice.problem == "the gateway is not set up: make gateway"
    assert choice.why == "model: coding (NEXT_MODEL in .factory/config.env)"


def test_fast_role_goes_to_local_fast(tmp_path):
    root = frontier_with(tmp_path, "fast", gateway_up=True)
    assert next_model.choose("build", root, {}).args[-2:] == ["--model", "local-fast"]


def test_next_model_in_local_env_wins_and_says_so(tmp_path):
    root = frontier_with(tmp_path, "sonnet", local="LOCAL_BASE_URL=\nNEXT_MODEL=fable\n")
    choice = next_model.choose("build", root, {})
    assert choice.args == ["--model", "fable"]
    assert choice.why == "model: fable (NEXT_MODEL in .factory/local.env)"


def test_next_model_in_config_env_when_local_env_has_none(tmp_path):
    root = frontier_with(tmp_path, "sonnet", local="NEXT_MODEL=\n")
    choice = next_model.choose("build", root, {})
    assert choice.args == ["--model", "sonnet"]
    assert choice.why == "model: sonnet (NEXT_MODEL in .factory/config.env)"


def test_the_local_file_factory_local_env_names_is_read(tmp_path):
    other = tmp_path / "elsewhere.env"
    other.write_text("NEXT_MODEL=haiku\n")
    choice = next_model.choose("build", project(tmp_path), {"FACTORY_LOCAL_ENV": str(other)})
    assert choice.args == ["--model", "haiku"]


def test_a_model_id_is_passed_as_given(tmp_path):
    root = frontier_with(tmp_path, "claude-opus-4-1:latest_v2.0")
    assert next_model.choose("build", root, {}).args == ["--model", "claude-opus-4-1:latest_v2.0"]


@pytest.mark.parametrize("word", ["opus sonnet", "opus;rm", "$(x)", "a/b", "--settings=x",
                                  "--dangerously-skip-permissions"])
def test_an_invalid_next_model_is_a_problem_that_never_shows_the_value(tmp_path, word):
    root = frontier_with(tmp_path, word)
    choice = next_model.choose("build", root, {})
    assert choice.problem and "NEXT_MODEL in .factory/config.env" in choice.problem
    assert word not in choice.problem and word not in choice.why


def bare(tmp_path: Path, text: str = "QUEUE_APPROVERS=a\n") -> Path:
    """A main checkout whose config.env is `text` alone."""
    root = tmp_path / "project"
    (root / ".factory").mkdir(parents=True)
    (root / ".factory" / "config.env").write_text(text)
    return root


def test_no_route_lines_at_all_is_claude_codes_own_default(tmp_path):
    root = bare(tmp_path)
    for kind in ("spec", "build"):
        choice = next_model.choose(kind, root, {})
        assert (choice.args, choice.problem) == ([], None)
        assert choice.why == ("model: Claude Code's own default (no ROUTE_ lines in "
                              ".factory/config.env)")


def test_no_route_lines_and_next_model_builds_on_next_model(tmp_path):
    root = bare(tmp_path, "QUEUE_APPROVERS=a\nNEXT_MODEL=sonnet\n")
    assert next_model.choose("build", root, {}).args == ["--model", "sonnet"]
    assert next_model.choose("spec", root, {}).args == []


def test_one_missing_route_line_among_others_is_a_problem(tmp_path):
    text = (PROFILES / "frontier.env").read_text().replace("ROUTE_T4_MODEL=opus\n", "")
    root = bare(tmp_path, text)
    for kind in ("spec", "build"):
        choice = next_model.choose(kind, root, {})
        assert choice.problem and "ROUTE_T4_MODEL" in choice.problem and choice.args == []


def test_a_wrong_route_line_is_a_problem(tmp_path):
    text = (PROFILES / "frontier.env").read_text().replace("ROUTE_T4_MODEL=opus",
                                                           "ROUTE_T4_MODEL=gpt")
    choice = next_model.choose("spec", bare(tmp_path, text), {})
    assert choice.problem and "ROUTE_T4_MODEL" in choice.problem and "gpt" not in choice.problem


@pytest.mark.parametrize("make", ["missing", "folder", "not-utf8", "relative"])
def test_a_missing_or_bad_factory_local_env_is_a_problem(tmp_path, make):
    root = project(tmp_path)
    named = tmp_path / "elsewhere.env"
    if make == "folder":
        named.mkdir()
    elif make == "not-utf8":
        named.write_bytes(b"NEXT_MODEL=\xff\xfe\n")
    value = "relative/local.env" if make == "relative" else str(named)
    choice = next_model.choose("build", root, {"FACTORY_LOCAL_ENV": value})
    assert choice.problem and "FACTORY_LOCAL_ENV" in choice.problem and choice.args == []
    assert str(tmp_path) not in choice.problem             # the path is never shown


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_an_unreadable_local_env_is_a_problem(tmp_path):
    root = project(tmp_path, local="NEXT_MODEL=haiku\n")
    path = root / ".factory" / "local.env"
    path.chmod(0)
    try:
        choice = next_model.choose("build", root, {})
    finally:
        path.chmod(0o600)
    assert choice.problem == ".factory/local.env cannot be read."


def test_an_unknown_profile_word_is_not_shown(tmp_path):
    root = project(tmp_path, extra="MODEL_PROFILE=secret-box\n")
    assert next_model.choose("spec", root, {}).why == "model: opus (T4)"


def test_every_line_of_the_example_local_env_loads(tmp_path):
    # A person may uncomment any `# NAME=` line of the example: local_models must accept it.
    lines = []
    for line in (ROOT / ".factory" / "local.env.example").read_text().splitlines():
        uncommented = line[2:] if line.startswith("# ") else line
        if local_models.NAME.fullmatch(uncommented.partition("=")[0]) and "=" in uncommented:
            lines.append(uncommented)
    names = {line.partition("=")[0] for line in lines}
    assert {"NEXT_MODEL", "CHECKER_MODEL_URL", "CHECKER_MODEL_NAME"} <= names
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text("\n".join(lines) + "\n")
    assert local_models.load(tmp_path).coding == "your-coding-model"


def test_a_local_env_with_next_model_still_loads_for_the_gateway(tmp_path):
    good = ("LOCAL_BASE_URL=http://localhost:8000/v1\nLOCAL_CODING_MODEL=c\nLOCAL_FAST_MODEL=f\n"
            "NEXT_MODEL=coding\n")
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "local.env").write_text(good)
    assert local_models.load(tmp_path).coding == "c"


# --- in next_task: the line first, the path absolute, nothing started on a problem ----------------


VERDICT = Verdict(ready=True, reason="ready", step="build", issue=7, step_id="P1-S7")
ISSUE = {"number": 7, "title": "Task 7", "body": "x"}


class Run:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        import subprocess
        return subprocess.CompletedProcess(args, 0, "", "")


def test_the_gateway_path_is_absolute_and_in_the_main_checkout(tmp_path, monkeypatch, capsys):
    root = project(tmp_path, "hybrid", gateway_up=True)
    wt = tmp_path / "project-7"                              # the worktree has no gateway folder
    wt.mkdir()
    monkeypatch.setattr(start_work, "start", lambda *a, **k: "7-task-7")
    run = Run()
    next_task.run_build(VERDICT, wt, run, ISSUE, None, environ={}, root=root)
    (args,) = [c for c in run.calls if c[0] == "claude"]
    path = Path(args[args.index("--settings") + 1])
    assert path.is_absolute() and path == root / ".factory/gateway/claude-settings.json"
    assert not path.is_relative_to(wt)
    assert args[1:5] == ["--settings", str(path), "--model", "local-coding"]
    assert capsys.readouterr().out.splitlines()[0] == ("model: coding (NEXT_MODEL in "
                                                       ".factory/config.env)")


def test_no_gateway_stops_before_the_branch_and_claude(tmp_path, monkeypatch, capsys):
    root = project(tmp_path, "hybrid")
    wt = tmp_path / "project-7"
    wt.mkdir()
    starts: list[object] = []
    monkeypatch.setattr(start_work, "start", lambda *a, **k: starts.append(a) or "7-task-7")
    run = Run()
    with pytest.raises(next_task.Refused, match="the gateway is not set up: make gateway"):
        next_task.run_build(VERDICT, wt, run, ISSUE, None, environ={}, root=root)
    assert starts == [] and run.calls == []
    assert "model: coding" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["spec", "build"])
def test_with_no_route_lines_claude_runs_plain(tmp_path, monkeypatch, capsys, kind):
    root = bare(tmp_path)
    wt = tmp_path / "project-7"
    wt.mkdir()
    monkeypatch.setattr(start_work, "start", lambda *a, **k: "7-task-7")
    run = Run()
    if kind == "spec":
        verdict = Verdict(ready=True, reason="ready", step="spec", issue=7, step_id="P1-S7")
        next_task.run_spec(verdict, wt, run, ISSUE, environ={}, root=root)
    else:
        verdict = VERDICT
        next_task.run_build(verdict, wt, run, ISSUE, None, environ={}, root=root)
    task = wt / ".factory/next/issue-7.md"
    (args,) = run.calls
    session = args[1:3] if kind == "build" else []      # #437: a build records its session id
    assert args == ["claude", *session, next_task.prompt_text(kind, verdict, task,
                                                              next_task.records_of(wt))]
    assert session == ([] if kind == "spec" else ["--session-id", args[2]])
    assert capsys.readouterr().out.splitlines()[0] == next_model.NO_ROUTES


def test_the_spec_session_runs_on_the_spec_check_level(tmp_path, capsys):
    root = project(tmp_path)
    wt = tmp_path / "project-7"
    wt.mkdir()
    run = Run()
    spec = Verdict(ready=True, reason="ready", step="spec", issue=7, step_id="P1-S7")
    next_task.run_spec(spec, wt, run, ISSUE, environ={}, root=root)
    (args,) = run.calls
    assert args[:3] == ["claude", "--model", "opus"] and len(args) == 4
    assert capsys.readouterr().out.startswith("model: opus (T4, profile frontier)\n")


def test_full_local_build_with_empty_next_model_is_t4_on_coding_through_the_gateway(tmp_path):
    root = project(tmp_path, "local", gateway_up=True)
    path = root / ".factory" / "config.env"
    path.write_text(path.read_text().replace("\nNEXT_MODEL=coding\n", "\nNEXT_MODEL=\n"))
    choice = next_model.choose("build", root, {})
    settings = root / ".factory" / "gateway" / "claude-settings.json"
    assert choice.args == ["--settings", str(settings), "--model", "local-coding"]
    assert choice.why == "model: coding (T4, profile local)"


def test_a_spec_step_at_a_local_t4_runs_through_the_gateway(tmp_path):
    root = project(tmp_path, "local", gateway_up=True)
    path = root / ".factory" / "config.env"
    path.write_text(path.read_text().replace("ROUTE_OPEN_WEIGHT=yes", "ROUTE_OPEN_WEIGHT=no"))
    choice = next_model.choose("spec", root, {})
    assert choice.args[-2:] == ["--model", "local-coding"]
    assert choice.why == "model: coding (T4, profile local)"


# Issue #414, fix round 1: a judgment build runs where the router sends judgment work (the level
# `make job` gives a job marked judgment), not on NEXT_MODEL of config.env.

def test_a_judgment_build_under_hybrid_runs_at_t4_not_on_next_model(tmp_path):
    root = project(tmp_path, "hybrid")              # NEXT_MODEL=coding in config.env
    choice = next_model.choose("build", root, {}, judgment=True)
    assert choice.args == ["--model", "opus"] and choice.problem is None
    assert choice.why == "model: opus (judgment: T4, profile hybrid)"
    # a routine build there still runs on NEXT_MODEL
    assert next_model.choose("build", root, {}).model == "coding"


def test_a_judgment_build_under_frontier_runs_at_t4(tmp_path):
    root = frontier_with(tmp_path, "sonnet")
    choice = next_model.choose("build", root, {}, judgment=True)
    assert choice.args == ["--model", "opus"]
    assert choice.why == "model: opus (judgment: T4, profile frontier)"


def test_a_judgment_build_under_local_runs_where_the_profile_routes_judgment(tmp_path):
    root = project(tmp_path, "local", gateway_up=True)
    choice = next_model.choose("build", root, {}, judgment=True)
    assert choice.args[-2:] == ["--model", "local-coding"] and choice.problem is None
    assert choice.why == "model: coding (judgment: T4, profile local)"


def test_next_model_in_local_env_still_wins_for_a_judgment_build(tmp_path):
    root = project(tmp_path, "hybrid", local="LOCAL_BASE_URL=\nNEXT_MODEL=sonnet\n")
    choice = next_model.choose("build", root, {}, judgment=True)
    assert choice.args == ["--model", "sonnet"]
    assert choice.why == "model: sonnet (NEXT_MODEL in .factory/local.env)"


def test_the_judgment_level_is_the_one_make_job_gives_judgment(tmp_path):
    import routing
    table = routing.load(routing.ROOT / routing.FILE)
    assert table.level_for(next_model.JUDGMENT_BUILD_KIND, "judgment", False) == "T4"


def test_make_next_passes_judgment_to_the_build_model(tmp_path, capsys):
    root = project(tmp_path, "hybrid")
    verdict = Verdict(ready=True, reason="ready", step="build", issue=7, judgment=True)
    choice = next_task.choose_model("build", root, {}, judgment=verdict.judgment)
    assert choice.model == "opus"
    assert capsys.readouterr().out == "model: opus (judgment: T4, profile hybrid)\n"
