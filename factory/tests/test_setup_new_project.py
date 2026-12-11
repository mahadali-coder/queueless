"""`./factory-setup --new`: the local stages, on a small starter with real git. The reset's
commands (`make`, `uv`) and `gh` are answered by stand-ins; git runs for real."""
import datetime
from pathlib import Path

import pytest
from setup import main as setup_main
from setup import new_project_path as npp
from setup.stages import Context, Stopped, run_stages
from setup.starter_text import readme_stub

import new_project as np
from setup_fakes import MODELS, Calls, FakeRun, ScriptedAsk, git, make_starter, models_files, write

CODEOWNERS = """# Control files. A change to any of these needs approval from the owner.
/factory/             @someone
/.github/             @someone
"""
CONFIG = """# settings
QUEUE_APPROVERS=
BOARD_OWNER=ElevexAISystems
BOARD_PROJECT=5
PRODUCT_PARTS=backend frontend deploy
DOCS_PATHS=README.md docs/guides
"""
SERVICE = 'service: app\nowner: "@<owner>"\nalert_owner: "@<owner>"  # the same\n'
DEPLOY_README = """# Deploy

| What | Key | Value |
|---|---|---|
| Service owner | `owner` | `@<owner>` |
| Alert owner | `alert_owner` | `@<owner>` |
"""
PROGRESS = """# Progress record

Copy this block into `steps/<step ID>.md` for each step:

    ## YYYY-MM-DD · P<phase>-S<step> · Short title

    - **Who / approved by:**
    - **Did / expected:**
    - **Lesson:**

## Older entries
"""
DOCS = ("architecture.md", "developer-guide.md", "user-guide.md")
NOTICE = "All rights reserved. No licence is granted yet.\n"
# The answers of a full run (#404: only what the person must decide): the kit, then the Models
# stage (#365): frontier, Claude Code, the review in CI. The example is kept, the owners and the
# licence are defaults on a personal account. A project has no step ID (issue #333).
FULL = [False, *MODELS]
# The local stages; Owners and Licence run after the GitHub repository (#404).
TITLES = ["Project name", "Reset the starter", "README and docs", "Production kit", "Models"]
ANSWERED = [*TITLES, "Owners", "Licence"]
OWN_REPO = "demo-owner/demo"


def local_stages(name):
    """The local stages, then Owners and Licence (with the repository known: a personal one)."""
    return npp.new_project_stages(name) + npp.owner_stages()


def starter(tmp_path: Path) -> Path:
    """The small starter with the files the stages edit, and `origin/main` at its one commit."""
    root = make_starter(tmp_path)
    write(root / "CODEOWNERS", CODEOWNERS)
    write(root / ".factory/config.env", CONFIG)
    write(root / "deploy/service.yaml", SERVICE)
    write(root / "deploy/README.md", DEPLOY_README)
    write(root / "LICENSE", NOTICE)
    write(root / "progress/PROGRESS.md", PROGRESS)
    for name in DOCS:
        write(root / "docs/template" / name, f"# {name}\n")
    models_files(root)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "The starter's files")
    fetch_origin(root)
    return root


def fetch_origin(root: Path) -> None:
    if "origin" not in git(root, "remote").split():
        git(root, "remote", "add", "origin", str(root))
    git(root, "fetch", "-q", "origin")


def fake_run(answers: dict | None = None) -> FakeRun:
    return FakeRun({("make",): (0, ""), ("uv",): (0, ""), ("pnpm",): (0, ""),
                    ("gh", "api", "user", "-q", ".login"): (0, "demo-owner\n"),
                    ("gh", "api", "user", "-q", ".name"): (0, "Demo Owner\n"),
                    ("git", "config", "user.name"): (0, "Demo Owner\n"),
                    ("gh", "api", f"repos/{OWN_REPO}", "-q", ".owner.type"): (0, "User\n"),
                    **(answers or {})})


def context(root: Path, ask, run=None, lines=None) -> Context:
    """A kept history (--keep-history); test_setup_fresh_history.py has the default."""
    said = lines if lines is not None else []
    return Context(root=root, ask=ask, run=run or fake_run(), say=said.append,
                   values={"history": "kept", "repo": OWN_REPO}, log=root.parent / "setup.log")


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def status(root: Path) -> str:
    return git(root, "status", "--porcelain", "--untracked-files=all")


def step_files(root: Path) -> set[str]:
    return {path.name for path in (root / "progress/steps").glob("*.md")}


def test_a_full_local_run_leaves_the_expected_tree(tmp_path):
    root = starter(tmp_path)
    before = head(root)
    steps_before = step_files(root)
    ask = ScriptedAsk(list(FULL))
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    assert run_stages(ctx, local_stages("demo")) == 0, lines
    ask.finished()
    # #404: the example is kept, and the owners and the licence are defaults, each said
    assert list(root.glob("examples/*/manifest.yaml"))
    assert npp.KEPT_EXAMPLE in lines and npp.OWNERS_LINE.format(handle="@demo-owner") in lines
    assert any(line.startswith("LICENSE: Copyright") and "edit LICENSE" in line for line in lines)
    assert not any("Go on?" in question or "example" in question for question in ask.questions)
    rules = [line for line in (root / "CODEOWNERS").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert rules and all(line.split()[-1] == "@demo-owner" for line in rules)
    config = (root / ".factory/config.env").read_text()
    assert "QUEUE_APPROVERS=demo-owner\n" in config
    assert "PRODUCT_PARTS=backend frontend\n" in config
    # #363: the project's own docs, not the starter's guides
    assert ("DOCS_PATHS=README.md docs/architecture.md docs/developer-guide.md "
            "docs/user-guide.md\n") in config
    assert 'owner: "@demo-owner"' in (root / "deploy/service.yaml").read_text()
    assert "`@demo-owner`" in (root / "deploy/README.md").read_text()
    assert (root / "README.md").read_text() == readme_stub("demo")
    for name in DOCS:
        assert (root / "docs" / name).read_text() == f"# {name}\n"
    year = datetime.date.today().year
    assert (root / "LICENSE").read_text() == f"Copyright {year} Demo Owner. All rights reserved.\n"
    # No step file and no reminder to fill one in (issue #333).
    assert step_files(root) == steps_before
    assert not any("progress/steps" in line for line in lines)
    assert ctx.values["name"] == "demo" and "step" not in ctx.values
    assert ctx.values["owner_handle"] == "@demo-owner" and ctx.values["owners_default"] == "yes"
    assert ctx.values["licence_holder"] == "Demo Owner"
    assert "MODEL_PROFILE=frontier\n" in config and "SPEC_REVIEW_WHERE=ci\n" in config
    assert head(root) == before
    assert not any(line.startswith("Step ") for line in lines)   # the reset's output: the log
    assert "Step 6 of 6: Run the gate\n  skipped (--no-check)" in ctx.log.read_text()


def test_a_second_run_asks_nothing_already_answered(tmp_path):
    root = starter(tmp_path)
    first = ScriptedAsk(list(FULL))
    assert run_stages(context(root, first), local_stages("demo")) == 0
    first.finished()
    ask = ScriptedAsk([])
    run = fake_run()
    lines: list[str] = []
    ctx = context(root, ask, run, lines)
    assert run_stages(ctx, local_stages(None)) == 0
    ask.finished()
    assert [line for line in lines if line.startswith("✓")] == \
        [f"✓ {title} (already done)" for title in ANSWERED]
    assert not any(call["command"][:1] in (["make"], ["uv"]) for call in run.calls)
    assert ctx.values["name"] == "demo" and "step" not in ctx.values
    assert ctx.values["owner_handle"] == "@demo-owner"


# The answers each stage takes, in order (the name comes from `--new`).
ANSWERS = [[], [], [], [False], MODELS, [], []]


@pytest.mark.parametrize("stop", range(1, 8))
def test_resume_after_each_stage(tmp_path, stop):
    root = starter(tmp_path)
    steps_before = step_files(root)
    stages = local_stages("demo")
    first = ScriptedAsk([answer for part in ANSWERS[:stop] for answer in part])
    assert run_stages(context(root, first), stages[:stop]) == 0
    first.finished()
    ask = ScriptedAsk([answer for part in ANSWERS[stop:] for answer in part])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), local_stages("demo")) == 0
    ask.finished()
    # Stage 1 is done only once the reset has renamed the project; the others once they ran.
    for title in ([] if stop == 1 else ANSWERED[:stop]):
        assert f"✓ {title} (already done)" in lines
    assert step_files(root) == steps_before
    assert "QUEUE_APPROVERS=demo-owner\n" in (root / ".factory/config.env").read_text()
    assert (root / "README.md").read_text() == readme_stub("demo")


def fail_after(monkeypatch, name: str):
    """Step 1 and steps 4 and 5 run no command: their failure is a raise inside the step."""
    real = getattr(np, name)

    def broken(*args, **kwargs):
        if name == "_remove_modules":
            real(*args, **kwargs)
        raise np.StepError(f"{name} broke")
    monkeypatch.setattr(np, name, broken)


@pytest.mark.parametrize(("step", "fail", "halfway"), [
    (1, "_remove_modules", True),        # after its deletions
    (2, "make api-client", True),
    (3, "uv lock", True),
    (4, "start_changelog", True),
    (5, "start_step_index", False),
    (6, "make check", False),
])
def test_a_half_done_reset_stops_with_the_undo_line(tmp_path, monkeypatch, step, fail, halfway):
    root = starter(tmp_path)
    if fail.startswith("_") or fail.startswith("start_"):
        fail_after(monkeypatch, fail)
        calls = Calls()
    else:
        calls = Calls(fail=fail)
    assert np.run(root, "demo", check=True, call=calls) == 2
    monkeypatch.undo()
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    reset = npp.new_project_stages("demo")[1]
    ctx.values["name"] = "demo"
    if halfway:
        assert reset.done(ctx) is False
        with pytest.raises(Stopped) as stopped:
            reset.do(ctx)
        assert str(stopped.value) == (f"The reset stopped halfway. Run: {np.UNDO}, then "
                                      f"./factory-setup again. {npp.UNDO_WARNING}")
        assert run_stages(ctx, npp.new_project_stages("demo")[:2]) == 2
        assert f"Stopped: {stopped.value}" in lines
    else:
        assert reset.done(ctx) is True
    ask.finished()


def test_a_fresh_starter_is_not_reset_yet(tmp_path):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    assert npp.new_project_stages("demo")[1].done(ctx) is False


def test_a_failed_reset_stops_and_names_the_log(tmp_path):
    root = starter(tmp_path)
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run({("make", "api-client"): (2, "")}), lines)
    assert run_stages(ctx, npp.new_project_stages("demo")[:2]) == 2
    ask.finished()
    stopped = next(line for line in lines if line.startswith("Stopped:"))
    assert str(ctx.log) in stopped
    assert f"To undo: {np.UNDO}." in stopped and npp.UNDO_WARNING in stopped
    assert "Step failed: Make the API description again" in ctx.log.read_text()


def test_the_reset_asks_nothing(tmp_path):
    # #404: no "Keep the example module?" and no "This renames the project ... Go on? [y/N]"
    root = starter(tmp_path)
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines)
    assert run_stages(ctx, npp.new_project_stages("demo")[:2]) == 0
    ask.finished()
    assert ask.questions == []
    assert npp.answers(ctx)["keep_example"] == "yes"
    assert "Resetting the starter: the project becomes demo." in lines


class KeepCheck(ScriptedAsk):
    """Keeps the check of each text question, to try answers the script would refuse."""

    def __init__(self, answers):
        super().__init__(answers)
        self.checks = []

    def text(self, question, default, check=None):
        self.checks.append(check)
        return super().text(question, default, check)


def test_bad_names_are_asked_again(tmp_path):
    root = starter(tmp_path)
    ask = KeepCheck(["demo"])
    lines: list[str] = []
    ctx = context(root, ask, lines=lines)
    name = npp.new_project_stages("Bad_Name")[0]
    assert not name.done(ctx)
    name.do(ctx)
    ask.finished()
    assert ctx.values["name"] == "demo"
    assert any("Bad_Name" in line and "not allowed" in line for line in lines)
    check = ask.checks[0]
    assert check("demo") is None
    for bad in ("Bad_Name", "app", "shop-test", "x"):
        assert check(bad) == np.name_problems(bad)[0]


def test_a_good_name_from_new_is_not_asked(tmp_path):
    ctx = context(starter(tmp_path), ScriptedAsk([]))
    npp.new_project_stages("demo")[0].do(ctx)
    assert ctx.values["name"] == "demo"


def licence(root, run=None, **values):
    ctx = context(root, ScriptedAsk([]), run)
    ctx.values.update(values)
    stage = npp.owner_stages()[1]
    assert not stage.done(ctx)
    stage.do(ctx)
    ctx.ask.finished()
    return ctx


def test_the_licence_is_a_default_held_by_the_git_name_on_a_personal_account(tmp_path):
    root = starter(tmp_path)
    ctx = licence(root)
    year = datetime.date.today().year
    assert (root / "LICENSE").read_text() == f"Copyright {year} Demo Owner. All rights reserved.\n"
    assert ctx.values["licence_holder"] == "Demo Owner"


def test_the_licence_of_an_organisation_is_held_by_its_name(tmp_path):
    root = starter(tmp_path)
    run = fake_run({("gh", "api", "repos/demo-org/demo", "-q", ".owner.type"):
                    (0, "Organization\n"),
                    ("gh", "api", "orgs/demo-org", "-q", ".name"): (0, "Demo Org Inc\n")})
    licence(root, run, repo="demo-org/demo")
    assert "Demo Org Inc. All rights reserved." in (root / "LICENSE").read_text()
    nameless = starter(tmp_path / "b")
    run.answers[("gh", "api", "orgs/demo-org", "-q", ".name")] = (0, "\n")
    licence(nameless, run, repo="demo-org/demo")
    assert "demo-org. All rights reserved." in (nameless / "LICENSE").read_text()


def test_owners_are_asked_only_for_an_organisation(tmp_path):
    root = starter(tmp_path)
    run = fake_run({("gh", "api", "repos/demo-org/demo", "-q", ".owner.type"):
                    (0, "Organization\n")})
    ask = ScriptedAsk(["@demo-org/team"])
    ctx = context(root, ask, run)
    ctx.values["repo"] = "demo-org/demo"
    assert run_stages(ctx, npp.owner_stages()[:1]) == 0
    ask.finished()
    assert ask.questions == [npp.OWNERS_QUESTION]
    assert "@demo-org/team" in (root / "CODEOWNERS").read_text()
    assert "owners_default" not in ctx.values


def test_the_licence_answer_later_of_an_older_set_up_holds(tmp_path):
    root = starter(tmp_path)
    npp.save_answer(context(root, ScriptedAsk([])), "licence", "later")
    ctx = context(root, ScriptedAsk([]))           # a new run: nothing in ctx.values
    assert npp.owner_stages()[1].done(ctx)
    assert ctx.values["licence"] == "later"
    assert status(root) == ""                        # the answer is kept in the git folder
    git_dir = Path(git(root, "rev-parse", "--absolute-git-dir").strip())
    assert (git_dir / "factory-setup-answers").read_text() == "licence=later\n"


def test_the_keep_kit_answer_holds_on_the_next_run(tmp_path):
    root = starter(tmp_path)
    first = ScriptedAsk([True])
    npp.new_project_stages("demo")[3].do(context(root, first))
    first.finished()
    ctx = context(root, ScriptedAsk([]))
    assert npp.new_project_stages("demo")[3].done(ctx)
    assert ctx.values["keep_kit"] == "yes"
    assert status(root) == ""


def test_both_kept_answers_survive_a_whole_second_run(tmp_path):
    root = starter(tmp_path)
    first = ScriptedAsk([True, *MODELS])
    assert run_stages(context(root, first), local_stages("demo")) == 0
    first.finished()
    ask = ScriptedAsk([])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), local_stages("demo")) == 0
    ask.finished()
    assert "✓ Licence (already done)" in lines and "✓ Production kit (already done)" in lines


def test_step_1_failing_partway_stops_the_next_run_with_the_undo_line(tmp_path, monkeypatch):
    root = starter(tmp_path)

    def broken(*args, **kwargs):
        raise np.StepError("the group edit broke")
    monkeypatch.setattr(np, "remove_group", broken)   # after the registry edit, before deletes
    assert np.run(root, "demo", check=True, call=Calls()) == 2
    monkeypatch.undo()
    assert list(root.glob("examples/*/manifest.yaml")) and status(root)
    ask = ScriptedAsk([])
    lines: list[str] = []
    assert run_stages(context(root, ask, lines=lines), npp.new_project_stages("demo")) == 2
    ask.finished()
    stopped = next(line for line in lines if line.startswith("Stopped:"))
    assert "backend/src/app/modules/registry.py" in stopped
    assert f"run: {np.UNDO}" in stopped and npp.UNDO_WARNING in stopped


def test_a_changelog_entry_left_over_means_the_reset_is_not_done(tmp_path):
    root = starter(tmp_path)
    assert np.run(root, "demo", check=True, call=Calls()) == 0
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    reset = npp.new_project_stages("demo")[1]
    assert reset.done(ctx)
    write(root / "changelog.d/99-starter-change.md", "- a change of the starter.\n")
    assert not reset.done(ctx)
    with pytest.raises(Stopped, match="halfway"):
        reset.do(ctx)


def test_the_reset_gets_the_child_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("NAME", "someone")
    monkeypatch.setenv("MAKEFLAGS", "-j9")
    root = starter(tmp_path)
    run = fake_run()
    ctx = context(root, ScriptedAsk([]), run)
    ctx.values["name"] = "demo"
    npp.new_project_stages("demo")[1].do(ctx)
    made = [call for call in run.calls if call["command"][:1] in (["make"], ["uv"])]
    assert made and all(call["env"] is not None for call in made)
    for call in made:
        assert "NAME" not in call["env"] and "MAKEFLAGS" not in call["env"]
        assert call["env"]["PATH"]


def test_keeping_the_kit_keeps_deploy(tmp_path):
    root = starter(tmp_path)
    ask = ScriptedAsk([True])
    ctx = context(root, ask)
    kit = npp.new_project_stages("demo")[3]
    kit.do(ctx)
    ask.finished()
    assert ask.questions == [npp.KIT_QUESTION]
    assert "deploy this app to a server you run" in npp.KIT_QUESTION
    assert kit.done(ctx)
    assert "PRODUCT_PARTS=backend frontend deploy\n" in (root / ".factory/config.env").read_text()


def test_committed_needs_the_named_backend_in_a_commit_with_a_refs_line(tmp_path):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    assert npp.committed(ctx) is False
    git(root, "commit", "-q", "--allow-empty", "-m", "Start demo", "-m", "Refs #1")
    assert npp.committed(ctx) is False            # HEAD's backend is still the starter's
    write(root / "backend/pyproject.toml", '[project]\nname = "demo-backend"\n')
    git(root, "commit", "-qam", "Start demo", "-m", "Step: P11-S1")
    assert npp.committed(ctx) is False            # no Refs line: not the set-up's commit
    # The first commit of a project has no Step line (issue #333); one made before has.
    git(root, "commit", "-q", "--amend", "-m", "Start demo", "-m", "Refs #1")
    assert npp.committed(ctx) is True
    git(root, "commit", "-q", "--amend", "-m", "Start demo", "-m", "Refs #1", "-m",
        "Step: P11-S1")
    assert npp.committed(ctx) is True
    git(root, "commit", "-q", "--allow-empty", "-m", "Later work")
    assert npp.committed(ctx) is True             # still, with HEAD further on


def test_once_committed_the_question_stages_are_done(tmp_path):
    root = starter(tmp_path)
    write(root / "backend/pyproject.toml", '[project]\nname = "demo-backend"\n')
    git(root, "commit", "-qam", "Start demo", "-m", "Refs #1")
    ctx = context(root, ScriptedAsk([]))
    stages = local_stages("demo")
    for stage in (stages[1], stages[2], stages[3], stages[6]):
        assert stage.done(ctx), stage.title


def test_new_runs_the_machine_stages_then_the_local_ones(monkeypatch):
    # The real clone: in a project that is set up, --new stops at once (issue #338).
    monkeypatch.setattr(setup_main.state, "set_up_already", lambda root: False)
    seen = []
    monkeypatch.setattr(setup_main, "run_stages",
                        lambda ctx, stages: seen.append([s.title for s in stages]) or 0)
    ask = ScriptedAsk([])
    assert setup_main.main(["--new", "demo"], ask=ask, run=FakeRun()) == 0
    ask.finished()
    titles = seen[0]
    # #396: the tools (gh among them) before the GitHub sign-in.
    # #453: the AI tool plugins right after the tools.
    assert titles[:6] == ["tools", "AI tool plugins", "GitHub sign-in", "GitHub permissions",
                          "git sign-in for pushes", "git identity"]
    assert titles[6:6 + len(TITLES)] == TITLES     # then the GitHub stages (test_setup_github)


def test_the_log_is_for_its_owner_only(tmp_path):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    ctx.log = tmp_path / "logs" / "demo.log"
    ctx.values["name"] = "demo"
    npp.new_project_stages("demo")[1].do(ctx)
    assert ctx.log.stat().st_mode & 0o777 == 0o600
    assert ctx.log.parent.stat().st_mode & 0o777 == 0o700


# --- issue #314: keep the example module; the checks run once, at the first push

class KeepDefaults(ScriptedAsk):
    """Keeps the default of each yes/no question."""

    def __init__(self, answers):
        super().__init__(answers)
        self.defaults = []

    def yes(self, question, default):
        self.defaults.append(default)
        return super().yes(question, default)


def test_the_example_is_kept_without_a_question_and_saved(tmp_path):
    root = starter(tmp_path)
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines)
    ctx.values["name"] = "demo"
    reset = npp.new_project_stages("demo")[1]
    reset.do(ctx)
    ask.finished()
    assert npp.KEPT_EXAMPLE in lines and "make remove-example" in npp.KEPT_EXAMPLE
    assert npp.answers(ctx)["keep_example"] == "yes"
    assert ctx.values["keep_example"] == "yes"
    assert (root / "examples/sample/manifest.yaml").is_file()
    assert (root / "backend/src/app/modules/sample/routes.py").is_file()
    assert reset.done(ctx) is True
    again = context(root, ScriptedAsk([]))           # a new run: nothing in ctx.values
    assert reset.done(again) is True and again.values["keep_example"] == "yes"


def test_a_no_saved_by_an_older_set_up_removes_the_example(tmp_path):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    npp.save_answer(ctx, "keep_example", "no")
    npp.new_project_stages("demo")[1].do(ctx)
    assert npp.answers(ctx)["keep_example"] == "no"
    assert not (root / "examples/sample").exists()
    assert "keep_example" not in ctx.values


def test_a_kept_second_run_asks_nothing(tmp_path):
    root = starter(tmp_path)
    first = ScriptedAsk(list(FULL))
    assert run_stages(context(root, first), npp.new_project_stages("demo")) == 0
    first.finished()
    assert (root / "examples/sample/manifest.yaml").is_file()
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines)
    assert run_stages(ctx, npp.new_project_stages(None)) == 0
    ask.finished()
    assert "✓ Reset the starter (already done)" in lines
    assert ctx.values["keep_example"] == "yes"


def test_the_reset_from_setup_runs_no_gate_and_says_when_the_checks_run(tmp_path, monkeypatch):
    root = starter(tmp_path)
    seen = {}
    real = np.run

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)
    monkeypatch.setattr(np, "run", spy)
    run = fake_run()
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines)
    ctx.values["name"] = "demo"
    npp.new_project_stages("demo")[1].do(ctx)
    assert seen["check"] is False and seen["keep_examples"] is True
    assert not any(call["command"][:2] == ["make", "check"] for call in run.calls)
    assert "The checks run once, at the first push." in lines
    assert not any("runs the gate" in line for line in lines)


@pytest.mark.parametrize(("fail", "halfway"), [
    ("uv lock", True), ("start_changelog", True), ("start_step_index", False)])
def test_a_half_done_kept_reset_stops_with_the_undo_line(tmp_path, monkeypatch, fail, halfway):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    npp.save_answer(ctx, "keep_example", "yes")
    if fail.startswith("start_"):
        fail_after(monkeypatch, fail)
        calls = Calls()
    else:
        calls = Calls(fail=fail)
    assert np.run(root, "demo", check=False, call=calls, keep_examples=True) == 2
    monkeypatch.undo()
    reset = npp.new_project_stages("demo")[1]
    if halfway:
        assert reset.done(ctx) is False
        with pytest.raises(Stopped, match="stopped halfway"):
            reset.do(ctx)
    else:
        assert reset.done(ctx) is True


def test_a_fresh_starter_with_keep_saved_is_not_halfway(tmp_path):
    root = starter(tmp_path)
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    npp.save_answer(ctx, "keep_example", "yes")
    reset = npp.new_project_stages("demo")[1]
    assert reset.done(ctx) is False
    reset.do(ctx)                                    # asks nothing
    assert reset.done(ctx) is True


def test_a_kept_reset_made_by_hand_is_done_not_halfway(tmp_path):
    """`make new-project KEEP_EXAMPLES=1` by hand, then ./factory-setup: no saved answer."""
    root = starter(tmp_path)
    assert np.run(root, "demo", check=False, call=Calls(), keep_examples=True) == 0
    ctx = context(root, ScriptedAsk([]))
    ctx.values["name"] = "demo"
    assert npp.new_project_stages("demo")[1].done(ctx) is True
    assert ctx.values["keep_example"] == "yes"


def test_the_whole_path_says_its_total_time_when_it_finished(monkeypatch, tmp_path):
    # #382: each stage's time goes to the log (setup/stages.py); --new says the total on screen.
    monkeypatch.setattr(setup_main.state, "set_up_already", lambda root: False)
    monkeypatch.setattr(setup_main, "run_stages", lambda ctx, stages: 0)
    said: list[str] = []
    monkeypatch.setattr(setup_main, "Screen", lambda *a, **k: said.append)
    assert setup_main.main(["--new", "demo"], ask=ScriptedAsk([]), run=FakeRun()) == 0
    assert said and said[-1].startswith("Set-up took 0 min 0 s (every stage done).")


def test_the_whole_path_says_no_total_when_it_stopped(monkeypatch):
    monkeypatch.setattr(setup_main.state, "set_up_already", lambda root: False)
    monkeypatch.setattr(setup_main, "run_stages", lambda ctx, stages: 2)
    said: list[str] = []
    monkeypatch.setattr(setup_main, "Screen", lambda *a, **k: said.append)
    assert setup_main.main(["--new", "demo"], ask=ScriptedAsk([]), run=FakeRun()) == 2
    assert not any(line.startswith("Set-up took") for line in said)


# --- issue #383: a Codex person through the whole new-project path

def test_a_codex_person_is_not_asked_about_claude_code_and_make_next_starts_codex(tmp_path):
    from setup.summary import summary_lines

    import ai_tool
    root = starter(tmp_path)
    # the Models stage: frontier, Codex (the second harness), not signed in yet, the review in CI
    ask = ScriptedAsk([*FULL[:-len(MODELS)], 0, 1, False, 0])
    lines: list[str] = []
    ctx = context(root, ask, fake_run({("codex", "login", "status"): (1, "Not logged in\n")}),
                  lines=lines)
    assert run_stages(ctx, npp.new_project_stages("demo")) == 0, lines
    ask.finished()
    assert not any("Claude Code" in question for question in ask.questions)
    assert any("codex login" in line for line in lines)
    assert ai_tool.chosen(root, {}) == "codex"
    assert "AI_TOOL=codex\n" in (root / ".factory/local.env").read_text()
    summary = "\n".join(summary_lines({**ctx.values, "repo": "demo-org/demo"}))
    assert "(and sign in: codex login)" in summary and "/login" not in summary
