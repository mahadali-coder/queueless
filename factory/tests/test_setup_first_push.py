"""`./factory-setup --new`: the first commit, the first push and the first CI run. git runs for
real; a local bare repository stands in for `origin`; every `gh` call is answered by a
stand-in."""
import json
import shutil
from pathlib import Path

import pytest
from setup import first_push as fp
from setup import github_steps as gs
from setup import new_project_path as npp
from setup.stages import Context, run_stages
from setup.summary import summary_lines

import new_project as np
from setup_fakes import FakeRun, ScriptedAsk, git, write
from test_setup_github import gh_answers, labels_json
from test_setup_new_project import FULL, fake_run, starter

ROOT = Path(__file__).resolve().parents[2]
REPO = "demo-org/demo"
URL = "https://github.com/demo-org/demo.git"
RUN_URL = "https://github.com/demo-org/demo/actions/runs/11"
TITLES = ["Check the step list", "First commit", "First push", "First CI run", "Summary"]
# A project has no step ID (issue #333): the first commit has no Step line.
MESSAGE = ["Start demo from the factory starter", "", "Refs #1"]
EMPTY_INDEX = ("The starter's step IDs are gone from progress/step-index.txt, so the first CI "
               "run would fail. Restore it: git checkout starter/main -- "
               "progress/step-index.txt, then run ./factory-setup again.")
REMOTE_MAIN = "origin already has a main branch; factory-setup never pushes to an existing main."


@pytest.fixture(autouse=True)
def identity(monkeypatch):
    """git commits through the runner, as the person would: the identity comes from here."""
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "Demo Owner")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "demo@example.org")


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    waits: list[int] = []
    monkeypatch.setattr(fp, "SLEEP", waits.append)
    return waits


def run_json(status: str = "completed", conclusion: str = "success") -> str:
    return json.dumps([{"databaseId": 11, "status": status, "conclusion": conclusion,
                        "url": RUN_URL}])


def ci_answers(**more) -> dict:
    return {("gh", "run", "list"): [(0, "[]"), (0, run_json("in_progress", ""))],
            ("gh", "run", "watch"): (0, ""), **more}


def context(root: Path, ask, run, lines: list[str] | None = None, **values) -> Context:
    """The tests here are of a kept history (--keep-history); test_setup_fresh_history.py has
    the default, a fresh one."""
    return Context(root=root, ask=ask, run=run, say=(lines if lines is not None else []).append,
                   values={"history": "kept", **values}, log=root.parent / "setup.log")


def full_starter(tmp_path: Path) -> Path:
    """The small starter with every file the local and the GitHub stages read."""
    root = starter(tmp_path)
    for relative in (".github/ISSUE_TEMPLATE/task.md", "factory/scripts/labels.sh"):
        shutil.copyfile(ROOT / relative, write(root / relative))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "The starter's GitHub files")
    git(root, "fetch", "-q", "origin")
    return root


def bare(tmp_path: Path) -> Path:
    folder = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(folder))
    return folder


def after_github(tmp_path: Path) -> tuple[Path, Path, dict]:
    """A starter after the local stages and the GitHub ones: `starter` is the starter and
    `origin` is a new, empty repository (here a bare one on disk)."""
    root = full_starter(tmp_path)
    ask = ScriptedAsk(list(FULL))
    assert run_stages(context(root, ask, fake_run()), npp.new_project_stages("demo")) == 0
    ask.finished()
    origin = bare(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", str(origin))
    return root, origin, {"name": "demo", "issue": "1", "repo": REPO,
                          "owner_type": "Organization", "token_expires": "2027-02-02"}


def commands(run: FakeRun) -> list[str]:
    return [" ".join(call["command"]) for call in run.calls]


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def stages(*titles: str):
    return [one for one in fp.first_push_stages() if one.title in titles]


# --- the first commit

def test_the_commit_holds_a_refs_line_and_sits_on_the_starter_history(tmp_path):
    root, _, values = after_github(tmp_path)
    starter_main = git(root, "rev-parse", "starter/main").strip()
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, FakeRun(), lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0, lines
    ask.finished()
    assert ask.questions == []          # #404: no "Commit these changes?"
    assert git(root, "log", "-1", "--format=%B", "HEAD").strip().splitlines() == MESSAGE
    assert git(root, "rev-parse", "HEAD^").strip() == starter_main
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert npp.committed(ctx)
    files = git(root, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert not any(name.startswith("progress/steps/") for name in files)   # no step file
    assert "examples/sample/manifest.yaml" not in files     # kept by the reset (#404)
    assert "backend/src/app/modules/sample/routes.py" not in files   # kept too
    screen = "\n".join(lines)
    assert "Refs #1" in screen and "Step:" not in screen
    assert len(lines) <= 30


def test_lock_and_api_files_changed_by_the_reset_are_expected(tmp_path):
    root, _, values = after_github(tmp_path)
    for relative in ("backend/uv.lock", "frontend/pnpm-lock.yaml", "backend/openapi.json",
                     "frontend/lib/api/schema.d.ts", "changelog.d/1-new.md"):
        write(root / relative, "made by the reset's commands\n")
    exact, prefixes = fp.expected_paths(root, values)
    for relative in (*np.WRITTEN, np.CONFIG, "CODEOWNERS", "LICENSE", "deploy/service.yaml",
                     "deploy/README.md", "docs/architecture.md", "docs/developer-guide.md",
                     "docs/user-guide.md", "progress/PROGRESS.md"):
        assert relative in exact, relative
    assert not any(path.startswith("progress/steps/") for path in exact)
    assert {"examples/", "changelog.d/"} <= set(prefixes)
    ask = ScriptedAsk([])
    ctx = context(root, ask, FakeRun(), **values)
    assert run_stages(ctx, stages("First commit")) == 0
    files = git(root, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert "backend/uv.lock" in files and "frontend/lib/api/schema.d.ts" in files


def test_an_unexpected_change_stops_before_the_commit(tmp_path):
    root, _, values = after_github(tmp_path)
    write(root / "notes/todo.txt", "mine\n")
    before = head(root)
    ask = ScriptedAsk([])
    lines: list[str] = []
    run = FakeRun()
    assert run_stages(context(root, ask, run, lines, **values), stages("First commit")) == 2
    assert head(root) == before
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert "notes/todo.txt" in stop
    assert not any(one.startswith(("git add", "git commit")) for one in commands(run))


def test_a_long_list_shows_twenty_and_the_rest_as_a_count(tmp_path):
    root, _, values = after_github(tmp_path)
    for number in range(30):
        write(root / f"changelog.d/{number}-x.md", "- x\n")
    lines: list[str] = []
    ask = ScriptedAsk([])
    assert run_stages(context(root, ask, FakeRun(), lines, **values), stages("First commit")) == 0
    listed = [line for line in lines if line.startswith("  changelog.d/")]
    assert len(listed) <= 20
    more = [line for line in lines if line.startswith("  and ") and line.endswith(" more")]
    assert len(more) == 1


def test_the_commit_is_made_without_a_question(tmp_path):
    # #404: no "Commit these changes?"
    root, _, values = after_github(tmp_path)
    before = head(root)
    ask = ScriptedAsk([])
    lines: list[str] = []
    assert run_stages(context(root, ask, FakeRun(), lines, **values),
                      stages("First commit")) == 0, lines
    ask.finished()
    assert head(root) != before


# --- the step list

def turn_the_step_record_on(root: Path) -> None:
    path = root / ".factory/config.env"
    path.write_text(path.read_text().replace("STEP_RECORD=off", "STEP_RECORD=on"))


def test_with_no_step_record_the_step_list_is_not_checked(tmp_path):
    # Issue #333: the progress check does not run, so the list cannot fail the first CI run.
    root, _, values = after_github(tmp_path)
    write(root / "progress/step-index.txt", "# no IDs at all\n")
    ctx = context(root, ScriptedAsk([]), FakeRun(), [], **values)
    assert "STEP_RECORD=off" in (root / ".factory/config.env").read_text()
    assert fp.first_push_stages()[0].done(ctx)


def test_a_missing_step_index_mark_is_put_back(tmp_path):
    root, _, values = after_github(tmp_path)
    turn_the_step_record_on(root)
    write(root / "progress/step-index.txt", "P1-S1\n# a note\nP3-S9\n")
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), FakeRun(), lines, **values)
    assert run_stages(ctx, stages("Check the step list")) == 0
    text = (root / "progress/step-index.txt").read_text()
    assert text == np.start_step_index("P1-S1\n# a note\nP3-S9\n")
    assert np.STARTER_STEPS_MARK in text
    assert fp.first_push_stages()[0].done(ctx)


@pytest.mark.parametrize("text", ["# a note\n", f"{np.STARTER_STEPS_MARK}\n",
                                  f"P20-S1\n{np.STARTER_STEPS_MARK}\n"])
def test_an_empty_step_index_stops_before_the_push(tmp_path, text):
    root, _, values = after_github(tmp_path)
    turn_the_step_record_on(root)
    write(root / "progress/step-index.txt", text)
    before = head(root)
    run = FakeRun(ci_answers())
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      fp.first_push_stages()) == 2
    assert f"Stopped: {EMPTY_INDEX}" in lines
    assert (root / "progress/step-index.txt").read_text() == text
    assert head(root) == before
    assert not any(one.startswith(("git commit", "git push", "git ls-remote"))
                   for one in commands(run))


# --- the first push

def test_the_push_uses_an_empty_gate_base(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKEFLAGS", "-j2")
    root, origin, values = after_github(tmp_path)
    run = FakeRun()
    ctx = context(root, ScriptedAsk([]), run, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 0
    push = [call for call in run.calls if call["command"][:2] == ["git", "push"]]
    assert len(push) == 1
    # #386: the gate ran first on this commit, so set-up's one push skips the hook.
    # It sends the checked commit by its ID (review fix 2), then sets main's upstream.
    assert push[0]["command"] == ["git", "push", "--no-verify", "origin",
                                  f"{head(root)}:refs/heads/main"]
    assert git(root, "rev-parse", "--abbrev-ref", "main@{upstream}").strip() == "origin/main"
    gate = next(call for call in run.calls if call["command"] == ["make", "check"])
    assert gate["env"]["CHECK_BASE"] == "" and gate["env"]["FACTORY_PROGRESS"] == "1"
    env = push[0]["env"]
    assert env["CHECK_BASE"] == "" and env.get("PATH") and "MAKEFLAGS" not in env
    assert git(origin, "rev-parse", "main").strip() == head(root)
    assert git(root, "rev-parse", "origin/main").strip() == head(root)
    order = [commands(run).index(one) for one in commands(run)
             if one.startswith(("git ls-remote --heads origin main", "git push"))]
    assert len(order) == 2 and order == sorted(order)


def test_an_existing_remote_main_stops_the_push(tmp_path):
    root, origin, values = after_github(tmp_path)
    git(root, "push", "-q", str(origin), "refs/remotes/starter/main:refs/heads/main")
    run = FakeRun()
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 2
    assert f"Stopped: {REMOTE_MAIN}" in lines
    assert not any(one.startswith("git push") for one in commands(run))


# --- the first CI run

@pytest.mark.parametrize(("policy", "words"), [
    ({"enabled": False}, "GitHub Actions is off"),
    ({"enabled": True, "allowed_actions": "selected"}, "limited to selected actions"),
    ({"enabled": True, "allowed_actions": "all"}, "within 3 minutes")])
def test_no_ci_run_reads_the_actions_policy(tmp_path, no_wait, policy, words):
    root, _, values = after_github(tmp_path)
    run = FakeRun({("gh", "run", "list"): (0, "[]"),
                   ("gh", "api", f"repos/{REPO}/actions/permissions"): (0, json.dumps(policy))})
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      fp.first_push_stages()) == 2
    assert sum(no_wait) == 180 and set(no_wait) == {10}
    stops = [line for line in lines if line.startswith("Stopped:")]
    assert len(stops) == 1 and words in stops[0]
    assert f"gh api repos/{REPO}/actions/permissions" in commands(run)
    lists = [call["command"] for call in run.calls if call["command"][:3] == ["gh", "run", "list"]]
    for command in lists:
        assert command[command.index("--repo") + 1] == REPO
        assert command[command.index("--workflow") + 1] == "factory-check.yml"
        assert command[command.index("--commit") + 1] == head(root)


def test_a_failed_ci_run_names_its_link_and_the_issue(tmp_path):
    root, _, values = after_github(tmp_path)
    run = FakeRun(ci_answers())
    run.answers[("gh", "run", "watch")] = (1, "")
    # #440: set-up reads the failed log; a failed step other than the package audit stops.
    run.answers[("gh", "run", "view")] = (0, "factory-check\tgate\t2026Z fail     test (5 ms)")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      fp.first_push_stages()) == 2
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert RUN_URL in stop and "keep this link for issue #291" in stop
    watch = next(call for call in run.calls if call["command"][:3] == ["gh", "run", "watch"])
    assert watch["command"] == ["gh", "run", "watch", "11", "--repo", REPO, "--exit-status",
                               "--interval", "30"]
    # Its output goes to the log; the screen gets an elapsed line every 30 s (issue #314).
    assert watch["interactive"] is False and watch["show"] is None
    assert watch["label"] == "the first CI run"


def test_a_second_run_after_the_push_only_checks_ci(tmp_path):
    root, _, values = after_github(tmp_path)
    first = FakeRun(ci_answers())
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), first, lines, **values),
                      fp.first_push_stages()) == 0, lines
    pushed = head(root)
    run = FakeRun({("gh", "run", "list"): (0, run_json())})
    ask = ScriptedAsk([])
    again: list[str] = []
    assert run_stages(context(root, ask, run, again, **values), fp.first_push_stages()) == 0
    assert head(root) == pushed
    assert [line for line in again if line.startswith("✓")] == \
        [f"✓ {title} (already done)" for title in TITLES[:-1]] + ["✓ Summary"]
    words = commands(run)
    assert not any(one.startswith(("git add", "git commit", "git push", "git ls-remote",
                                   "gh run watch")) for one in words)
    assert any(one.startswith("gh run list") for one in words)


# --- Tasks 6 to 8, end to end

def test_the_whole_path_twice_is_quiet_the_second_time(tmp_path):
    root = full_starter(tmp_path)
    origin = bare(tmp_path)
    # The push goes to the bare repository; `origin` still reads as the GitHub one.
    git(root, "config", f"url.{origin}.pushInsteadOf", URL)
    path = npp.new_project_stages("demo") + gs.github_stages() + fp.first_push_stages()
    answers = {**gh_answers(new=True), **fake_run().answers, **ci_answers(),
               ("git", "ls-remote"): (0, "")}
    # #404: owner demo-org, create; its owners (asked on an organisation); the board
    ask = ScriptedAsk([*FULL, 1, True, "@demo-owner", True, "made"])
    lines: list[str] = []
    ctx = context(root, ask, FakeRun(answers), lines)
    assert run_stages(ctx, path) == 0, lines
    ask.finished()
    assert git(origin, "rev-parse", "main").strip() == head(root)
    assert git(root, "log", "-1", "--format=%B").strip().splitlines() == MESSAGE

    again = {**answers, ("gh", "issue", "list"): (0, json.dumps(
        [{"number": 1, "title": "Set up the project"}])),
        ("gh", "label", "list"): (0, labels_json()),
        ("gh", "repo", "set-default", "--view"): (0, f"{REPO}\n"),
        ("gh", "run", "list"): (0, run_json())}
    ask = ScriptedAsk([])
    second: list[str] = []
    run = FakeRun(again)
    again_ctx = context(root, ask, run, second)
    assert run_stages(again_ctx, path) == 0, second
    ask.finished()
    always = {"Summary"}
    assert [line for line in second if line.startswith("✓")] == \
        [f"✓ {one.title}" if one.title in always else f"✓ {one.title} (already done)"
         for one in path]
    assert not any(one.startswith(("git add", "git commit", "git push", "gh repo create",
                                   "gh issue create", "gh secret set", "gh run watch", "sh ",
                                   "gh repo set-default demo", "make", "uv"))
                   for one in commands(run))
    summary = second[second.index("Summary") + 1:-1]
    assert summary == summary_lines(again_ctx.values)
    for key in ("name", "repo", "issue", "owner_type", "token_expires"):
        assert again_ctx.values[key] == ctx.values[key], key
    assert any(ctx.values["token_expires"] in line for line in summary)


# --- a second run on a finished project (issue #311)

FINISHED = "This clone is already the project demo; there is nothing to set up here."


def pushed(tmp_path: Path) -> tuple[Path, Path, dict]:
    """A project after its first commit and its first push to `origin` (a bare repository)."""
    root, origin, values = after_github(tmp_path)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 0
    return root, origin, values


def merge_a_pull_request(root: Path) -> None:
    """What GitHub does on a merge: a branch with a change of its own (here a second step file
    and a changelog entry), merged into main with a merge commit, pushed to origin."""
    git(root, "switch", "-q", "-c", "2-more")
    write(root / "progress/steps/P11-S2.md", "## the next step\n")
    write(root / "changelog.d/2-more.md", "- more\n")
    write(root / "README.md", "# demo\n\nOur own words now.\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "More\n\nRefs #2\n\nStep: P11-S2")
    git(root, "switch", "-q", "main")
    git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #3 from demo-org/2-more",
        "2-more")
    git(root, "push", "-q", "origin", "main")


def snapshot(root: Path) -> tuple[str, str, str, str]:
    return (head(root), git(root, "status", "--porcelain", "--untracked-files=all"),
            git(root, "remote", "-v"), (root / "README.md").read_text())


def run_main(root: Path) -> tuple[int, ScriptedAsk, FakeRun, list[str]]:
    from setup import main as setup_main
    ask = ScriptedAsk([])
    run = FakeRun()             # any command but git fails the test
    lines: list[str] = []
    code = setup_main.new_project(context(root, ask, run, lines), None)
    return code, ask, run, lines


def assert_finished(code: int, ask: ScriptedAsk, run: FakeRun, lines: list[str]) -> None:
    assert code == 0, lines
    assert ask.questions == []
    assert lines[0] == FINISHED
    assert any("./install.sh" in line and "make next" in line for line in lines[1:])
    assert len(lines) <= 3
    assert not any(one.startswith(("git add", "git commit", "git push", "git remote",
                                   "git reset", "git clean")) for one in commands(run))


def test_a_run_after_the_first_pull_request_merged_asks_and_writes_nothing(tmp_path):
    root, _, _ = pushed(tmp_path)
    merge_a_pull_request(root)
    before = snapshot(root)
    assert_finished(*run_main(root))
    assert snapshot(root) == before


def test_a_run_in_a_teammates_clone_asks_and_writes_nothing(tmp_path):
    root, origin, _ = pushed(tmp_path)
    merge_a_pull_request(root)
    mate = tmp_path / "mate"
    git(tmp_path, "clone", "-q", str(origin), str(mate))
    assert "starter" not in git(mate, "remote").split()
    before = snapshot(mate)
    assert_finished(*run_main(mate))
    assert snapshot(mate) == before
    assert git(mate, "remote").split() == ["origin"]


def test_the_local_stages_after_a_merge_ask_and_write_nothing(tmp_path):
    """Without the guard (no origin/main here), every local stage still reads as done."""
    root, _, _ = pushed(tmp_path)
    merge_a_pull_request(root)
    git(root, "remote", "remove", "origin")
    before = snapshot(root)
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines)
    assert run_stages(ctx, npp.new_project_stages(None)) == 0, lines
    assert ask.questions == []
    assert snapshot(root) == before
    assert npp.committed(ctx)


def test_a_changelog_entry_after_the_first_commit_is_not_a_half_done_reset(tmp_path):
    root, _, values = pushed(tmp_path)
    write(root / "changelog.d/5-next.md", "- the next change\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Next\n\nRefs #5\n\nStep: P11-S2")
    lines: list[str] = []
    ask = ScriptedAsk([])
    ctx = context(root, ask, fake_run(), lines)
    assert run_stages(ctx, npp.new_project_stages(None)) == 0, lines
    assert not any("stopped halfway" in line for line in lines)
    assert ask.questions == []


def test_the_push_is_done_once_origin_main_holds_the_first_commit(tmp_path):
    root, _, values = pushed(tmp_path)
    merge_a_pull_request(root)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert fp._push_done(ctx)


# --- fix round 1: a first commit that lost its lines (squashed, reworded) or a shallow clone

ALREADY = ("This clone already holds the project demo (backend/pyproject.toml is renamed). "
           "There is nothing to reset.")


def squashed_clone(tmp_path: Path) -> Path:
    """A teammate's clone of a project whose history was squashed into one commit with no
    `Refs #` or `Step:` line."""
    root, _, _ = pushed(tmp_path)
    git(root, "checkout", "-q", "--orphan", "squashed")     # keeps the tree
    git(root, "commit", "-q", "-m", "Initial commit")
    other = tmp_path / "squashed.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    git(root, "push", "-q", str(other), "squashed:main")
    mate = tmp_path / "mate"
    git(tmp_path, "clone", "-q", str(other), str(mate))
    return mate


def test_a_squashed_history_asks_and_writes_nothing(tmp_path):
    mate = squashed_clone(tmp_path)
    before = snapshot(mate)
    code, ask, run, lines = run_main(mate)
    assert_finished(code, ask, run, lines)
    assert not any("git reset" in line for line in lines)
    assert snapshot(mate) == before


def test_a_shallow_clone_asks_and_writes_nothing(tmp_path):
    root, origin, _ = pushed(tmp_path)
    merge_a_pull_request(root)
    mate = tmp_path / "mate"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{origin}", str(mate))
    git(mate, "update-ref", "-d", "refs/remotes/origin/main")     # not even origin/main
    assert git(mate, "rev-parse", "--is-shallow-repository").strip() == "true"
    before = snapshot(mate)
    code, ask, run, lines = run_main(mate)
    assert_finished(code, ask, run, lines)
    assert not any("git reset" in line for line in lines)
    assert snapshot(mate) == before


def test_the_reset_never_runs_or_advises_a_reset_on_a_renamed_project(tmp_path):
    mate = squashed_clone(tmp_path)
    write(mate / "changelog.d/9-later.md", "- later\n")     # what made it look half done
    before = snapshot(mate)
    ask = ScriptedAsk([])
    lines: list[str] = []
    run = fake_run()
    ctx = context(mate, ask, run, lines, name="demo")
    reset = next(one for one in npp.new_project_stages("demo") if one.title == "Reset the starter")
    assert run_stages(ctx, [reset]) == 2
    assert f"Stopped: {ALREADY}" in lines
    assert not any("git reset" in line or "git clean" in line for line in lines)
    assert ask.questions == [] and snapshot(mate) == before
    assert not any(call["command"][:1] in (["make"], ["uv"]) for call in run.calls)


def test_a_run_with_the_persons_own_commit_on_top_asks_and_writes_nothing(tmp_path):
    root, _, _ = pushed(tmp_path)
    write(root / "notes.md", "mine\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "My own work")
    before = snapshot(root)
    assert_finished(*run_main(root))
    assert snapshot(root) == before


# --- issue #314: the example kept; progress on screen for the long waits

def test_the_first_commit_with_a_kept_example_passes(tmp_path):
    root = full_starter(tmp_path)
    ask = ScriptedAsk([True, *FULL[1:]])
    assert run_stages(context(root, ask, fake_run()), npp.new_project_stages("demo")) == 0
    ask.finished()
    assert (root / "examples/sample/manifest.yaml").is_file()
    origin = bare(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", str(origin))
    values = {"name": "demo", "issue": "1", "repo": REPO, "owner_type": "Organization"}
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), FakeRun(), lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0, lines
    files = git(root, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert "backend/pyproject.toml" in files
    assert not any(name.startswith("examples/sample") for name in files)
    assert git(root, "status", "--porcelain") == ""


def test_the_push_shows_the_gate_steps_and_names_the_log(tmp_path):
    root, _, values = after_github(tmp_path)
    run = FakeRun()
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 0
    gate = next(call for call in run.calls if call["command"] == ["make", "check"])
    assert gate["show"] == fp.GATE_LINES and gate["label"] == "the gate"
    assert gate["env"]["FACTORY_PROGRESS"] == "1"
    time_line = fp.TIME_LINE.format(log=ctx.log)
    assert time_line in lines and f"tail -f {ctx.log}" in time_line
    assert "before the push" in time_line
    assert lines.index(time_line) < len(lines) - 1


@pytest.mark.parametrize("line", ["start    lint", "pass     lint (6014 ms)",
                                  "fail     test (12 ms)", "skipped  mutation (0 ms)",
                                  "not run  scorecard (0 ms)",
                                  "running  test (2 min 30 s): pytest at 45%",
                                  "running  test (0 min 30 s): 812 lines of output",
                                  "running  dep_audit (1 min 0 s)"])
def test_the_gate_pattern_takes_the_step_lines(line):
    import re
    assert re.fullmatch(fp.GATE_LINES, line)


@pytest.mark.parametrize("line", ["....F...", "== test failed ==", "passed 12 tests",
                                  "pass the token=abc to it", "TOKEN=x pass", "",
                                  "running  test (2 min 30 s): token=abc",
                                  "running the token=abc"])
def test_the_gate_pattern_leaves_out_other_lines(line):
    import re
    assert not re.fullmatch(fp.GATE_LINES, line)


def test_the_ci_wait_says_the_time_and_the_elapsed_time(tmp_path, no_wait):
    root, _, values = after_github(tmp_path)
    run = FakeRun({("gh", "run", "list"): [(0, "[]")] * 8 + [(0, run_json("in_progress", ""))],
                   ("gh", "run", "watch"): (0, "")})
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, fp.first_push_stages()) == 0, lines
    ci = lines.index("First CI run")
    assert fp.CI_TIME_LINE.format(log=ctx.log) in lines[ci:]
    waited = [line for line in lines if line.startswith("  still waiting for the run to start")]
    assert waited == ["  still waiting for the run to start, 0 min 30 s",
                      "  still waiting for the run to start, 1 min 0 s"]


# --- #386: the gate runs before the push, so no connection waits on it ---------------------------

def test_the_gate_runs_before_the_push_holds_a_connection(tmp_path):
    root, origin, values = after_github(tmp_path)
    run = FakeRun()
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 0
    said = commands(run)
    gate = said.index("make check")
    push = said.index(f"git push --no-verify origin {head(root)}:refs/heads/main")
    assert said.index("git ls-remote --heads origin main") < gate < push
    assert fp.GATE_FIRST in lines and fp.PUSH_AFTER in lines
    assert git(origin, "rev-parse", "main").strip() == head(root)


def test_a_failed_gate_pushes_nothing(tmp_path):
    root, origin, values = after_github(tmp_path)
    run = FakeRun({("make", "check"): (2, "fail     test (12 ms)")})
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 2
    assert not any(one.startswith("git push") for one in commands(run))
    assert any(line.startswith("Stopped: the gate did not pass, so nothing was pushed")
               for line in lines)
    assert git(origin, "branch", "--list").strip() == ""


class ChangesWhileTheGateRuns(FakeRun):
    """A `make check` that leaves the tree or HEAD changed behind it."""

    def __init__(self, change):
        super().__init__()
        self.change = change

    def __call__(self, command, cwd, **kwargs):
        if command == ["make", "check"]:
            self.change(cwd)
        return super().__call__(command, cwd, **kwargs)


@pytest.mark.parametrize("change", [
    lambda root: (root / "factory" / "new-file.txt").write_text("new\n"),
    lambda root: (root / "README.md").write_text("changed\n"),
    lambda root: git(root, "commit", "-q", "--allow-empty", "-m", "Another commit")])
def test_a_tree_that_changed_between_the_gate_and_the_push_does_not_skip_the_hook(tmp_path,
                                                                                change):
    root, _, values = after_github(tmp_path)
    run = ChangesWhileTheGateRuns(change)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    run_stages(ctx, stages("Check the step list", "First commit", "First push"))
    push = [call for call in run.calls if call["command"][:2] == ["git", "push"]]
    assert [call["command"] for call in push] == [["git", "push", "-u", "origin", "main"]]
    assert push[0]["show"] == fp.GATE_LINES and push[0]["env"]["CHECK_BASE"] == ""
    assert fp.PUSH_WITH_HOOK.format(why="Files changed while the gate ran") in lines


def _detach(root):
    git(root, "checkout", "-q", "--detach")


def _move_main_away(root):
    # HEAD leaves main (same commit, clean tree), then main moves to another commit.
    git(root, "checkout", "-q", "-b", "elsewhere")
    tree = git(root, "rev-parse", "HEAD^{tree}").strip()
    other = git(root, "commit-tree", tree, "-p", "HEAD", "-m", "Moved main").strip()
    git(root, "update-ref", "refs/heads/main", other)


@pytest.mark.parametrize("change", [_detach, _move_main_away])
def test_main_moved_while_the_gate_ran_pushes_with_the_hook(tmp_path, change):
    root, _, values = after_github(tmp_path)
    run = ChangesWhileTheGateRuns(change)
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    run_stages(ctx, stages("Check the step list", "First commit", "First push"))
    push = [call["command"] for call in run.calls if call["command"][:2] == ["git", "push"]]
    assert push == [["git", "push", "-u", "origin", "main"]]
    assert fp.PUSH_WITH_HOOK.format(why=fp.MAIN_MOVED) in lines


def test_files_not_committed_before_the_push_run_the_gate_in_the_hook(tmp_path):
    root, _, values = after_github(tmp_path)
    run = FakeRun()
    lines: list[str] = []
    ctx = context(root, ScriptedAsk([]), run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0
    (root / "notes.txt").write_text("mine\n")
    run_stages(ctx, stages("First push"))
    assert "make check" not in commands(run)
    assert "git push -u origin main" in commands(run)
    assert fp.PUSH_WITH_HOOK.format(why=fp.DIFFERS) in lines
    assert fp.TIME_LINE.format(log=ctx.log) in lines        # the gate runs once, in the hook


def test_the_gates_line_on_which_factory_tests_run_reaches_the_screen():
    import re

    import check
    assert re.fullmatch(fp.GATE_LINES, check.RELEASE_LINE.format(version="1.0.10"))
    assert re.fullmatch(fp.GATE_LINES, check.EVERY_LINE.format(why="factory/RELEASE_TREE is "
                                                                    "missing"))
    assert not re.fullmatch(fp.GATE_LINES, "note: token=abc")
