"""`./factory-setup --new`: a fresh history, the default (issue #318). The first commit is the
root of a new history; `--keep-history` keeps the starter's (test_setup_first_push.py). git runs
for real; a local bare repository stands in for `origin`; `gh` is answered by a stand-in."""
import contextlib
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from setup import first_push as fp
from setup import fresh_history as fh
from setup import main as setup_main
from setup import new_project_path as npp
from setup.stages import Context, run_stages
from setup.summary import HISTORY_LINES, summary_lines

import install_record
import install_repo
import new_project as np
import progress_check
from setup_fakes import FakeRun, ScriptedAsk, git, write
from test_setup_first_push import (
    FINISHED,
    bare,
    ci_answers,
    commands,
    full_starter,
    head,
    merge_a_pull_request,
    run_json,
    snapshot,
    stages,
)
from test_setup_new_project import FULL, fake_run

ROOT = Path(__file__).resolve().parents[2]
# A project has no step ID (issue #333): no question, no step file, no Step line.
FRESH = list(FULL)
MESSAGE = ["Start demo from the factory starter", "", "Refs #1"]
STUB_RECORD = '{"stub": "the record of the real tree is tested below"}\n'
NEVER = ("git reset", "git clean", "git push --force", "git push -f", "git rebase")


@pytest.fixture(autouse=True)
def identity(monkeypatch):
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "Demo Owner")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "demo@example.org")


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(fp, "SLEEP", lambda seconds: None)


@pytest.fixture()
def stub_record(monkeypatch):
    """The small starter has no factory layer: the installer's plan is tested on a copy of the
    real tree (the last tests here)."""
    monkeypatch.setattr(fh, "record_text", lambda root: STUB_RECORD)


def context(root: Path, ask, run, lines: list[str] | None = None, **values) -> Context:
    return Context(root=root, ask=ask, run=run, say=(lines if lines is not None else []).append,
                   values=dict(values), log=root.parent / "setup.log")


def with_steps(tmp_path: Path) -> Path:
    """The small starter with step files of its own, as the real one has."""
    root = full_starter(tmp_path)
    write(root / "progress/steps/README.md", "One file per step.\n")
    write(root / "progress/steps/P3-S9.md", "## the starter's step\n")
    write(root / "progress/steps/P10-S2a.md", "## another\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "The starter's steps")
    git(root, "fetch", "-q", "origin")
    return root


def local_at_tag(tmp_path: Path, answers=FRESH, **values) -> tuple[Path, Context, list[str]]:
    """As `local`, on the tag clone `connected(tag=True)` made already."""
    root = tmp_path / "starter"
    ask = ScriptedAsk(list(answers))
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines, **values)
    assert run_stages(ctx, npp.new_project_stages("demo")) == 0, lines
    ask.finished()
    return root, ctx, lines


def local(tmp_path: Path, answers=FRESH, **values) -> tuple[Path, Context, list[str]]:
    root = with_steps(tmp_path)
    ask = ScriptedAsk(list(answers))
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines, **values)
    assert run_stages(ctx, npp.new_project_stages("demo")) == 0, lines
    ask.finished()
    return root, ctx, lines


def at_tag(root: Path) -> None:
    """A clone made with `gh repo clone ... -- --branch <tag>` (#403): HEAD is the release tag,
    with no local branch."""
    git(root, "tag", "v1.0.10")
    git(root, "checkout", "-q", "--detach", "v1.0.10")
    git(root, "branch", "-q", "-D", "main")


def connected(tmp_path: Path, tag: bool = False, **values) -> tuple[Path, Path, dict]:
    if tag:
        at_tag(with_steps(tmp_path))
        root, _, _ = local_at_tag(tmp_path, **values)
    else:
        root, _, _ = local(tmp_path, **values)
    origin = bare(tmp_path)
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", str(origin))
    return root, origin, {"name": "demo", "issue": "1", "repo": "demo-org/demo",
                          "owner_type": "Organization"}


def tree_now(root: Path) -> dict[str, bytes]:
    """The files git would hold now: tracked or new, less the deleted ones."""
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    deleted = set(git(root, "ls-files", "-z", "--deleted").split("\0"))
    return {name: (root / name).read_bytes() for name in filter(None, listed.split("\0"))
            if name not in deleted}


def tree_at(root: Path, ref: str) -> dict[str, bytes]:
    names = git(root, "ls-tree", "-r", "-z", "--name-only", ref).split("\0")
    return {name: subprocess.run(["git", "-C", str(root), "show", f"{ref}:{name}"],
                                 capture_output=True, check=True).stdout
            for name in filter(None, names)}


def answers_file(root: Path) -> str:
    return (root / ".git" / npp.ANSWERS_FILE).read_text()


# --- the local stages

def test_fresh_is_the_default_saved_and_the_starters_steps_leave(tmp_path):
    root, ctx, lines = local(tmp_path)
    assert "history=fresh\n" in answers_file(root)
    index = (root / "progress/step-index.txt").read_text()
    assert np.STARTER_STEPS_MARK not in index
    assert not any(npp.STEP_FORM.fullmatch(line.strip()) for line in index.splitlines())
    assert "# a note" in index
    assert sorted(path.name for path in (root / "progress/steps").iterdir()) == ["README.md"]
    assert "step" not in ctx.values
    assert not any("progress/steps" in line for line in lines)


def test_a_second_run_asks_nothing_and_a_late_flag_changes_nothing(tmp_path):
    root, _, _ = local(tmp_path)
    ask = ScriptedAsk([])
    lines: list[str] = []
    ctx = context(root, ask, fake_run(), lines, keep_history="yes")
    assert run_stages(ctx, npp.new_project_stages(None)) == 0, lines
    assert ask.questions == []
    assert ctx.values["history"] == "fresh" and "step" not in ctx.values
    assert lines.count(npp.FLAG_TOO_LATE) == 1
    assert "history=fresh\n" in answers_file(root)


def test_the_flag_keeps_the_history_and_the_starters_steps(tmp_path):
    root, ctx, _ = local(tmp_path, answers=FULL, keep_history="yes")
    assert "history=kept\n" in answers_file(root)
    assert (root / "progress/steps/P3-S9.md").is_file()
    assert np.STARTER_STEPS_MARK in (root / "progress/step-index.txt").read_text()
    assert "step" not in ctx.values


# --- the first commit

def test_the_first_commit_is_the_root_of_a_new_history(tmp_path, stub_record):
    root, _, values = connected(tmp_path)
    starter_main = git(root, "rev-parse", "starter/main").strip()
    expected = {**tree_now(root), install_record.RECORD: STUB_RECORD.encode()}
    ask = ScriptedAsk([])
    lines: list[str] = []
    run = FakeRun()
    ctx = context(root, ask, run, lines, **values)
    assert run_stages(ctx, stages("Check the step list", "First commit")) == 0, lines
    ask.finished()
    assert git(root, "rev-list", "--count", "main").strip() == "1"
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"
    assert git(root, "log", "-1", "--format=%B").strip().splitlines() == MESSAGE
    assert git(root, "log", "-1", "--format=%P").strip() == ""
    assert tree_at(root, "HEAD") == expected
    assert not set(git(root, "rev-list", "main").split()) & \
        set(git(root, "rev-list", "starter/main").split())
    assert git(root, "rev-parse", "starter/main").strip() == starter_main
    assert git(root, "show", "starter/main:README.md").startswith("# factory-starter")
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert git(root, "branch", "--list", fh.NEW_ROOT) == ""
    assert npp.committed(ctx)
    assert not any(name.startswith("progress/steps/P") for name in tree_at(root, "HEAD"))
    screen = [line for line in lines if line.startswith("The first commit")]
    assert len(screen) == 1 and "the whole project" in screen[0]
    assert f"{len(expected)} files" in screen[0]
    assert not any(line.startswith("  ") for line in lines)        # no list of files
    assert not any(one.startswith(NEVER) for one in commands(run))
    assert any(one.startswith("git checkout --orphan") for one in commands(run))


def test_a_path_outside_the_reset_still_stops_the_commit(tmp_path, stub_record):
    root, _, values = connected(tmp_path)
    write(root / "notes/todo.txt", "mine\n")
    before = head(root)
    run = FakeRun()
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      stages("First commit")) == 2
    stop = next(line for line in lines if line.startswith("Stopped:"))
    assert "notes/todo.txt" in stop
    assert head(root) == before
    assert not any(one.startswith(("git add", "git checkout", "git commit"))
                   for one in commands(run))


def test_own_commits_on_main_stop_a_fresh_history(tmp_path, stub_record):
    root, _, values = connected(tmp_path)
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    before = head(root)
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit")) == 2
    assert f"Stopped: {fh.OWN_COMMITS}" in lines
    assert head(root) == before


def own_main_beside(root: Path, branch: str = "work") -> str:
    """#430: HEAD goes to `branch`, at the starter's commit, with set-up's changes; the branch
    main gets an own commit on top. Nothing in the work tree changes. The own commit's ID."""
    tree = git(root, "rev-parse", "HEAD^{tree}").strip()
    own = git(root, "commit-tree", tree, "-p", "HEAD", "-m", "My work").strip()
    git(root, "checkout", "-q", "-b", branch)
    git(root, "update-ref", "refs/heads/main", own)
    return own


def test_own_commits_on_main_stop_a_fresh_history_from_another_branch(tmp_path, stub_record):
    """#430: HEAD holds only the starter's commits, but the new root would replace main, which
    holds an own commit: stop, and main still points to it."""
    root, _, values = connected(tmp_path)
    own = own_main_beside(root)
    before = head(root)
    run = FakeRun()
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      stages("First commit")) == 2, lines
    assert f"Stopped: {fh.OWN_COMMITS_ON_MAIN}" in lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == own
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "work"
    assert head(root) == before
    assert not any(one.startswith(("git add", "git checkout", "git commit", "git branch"))
                   for one in commands(run))


def test_a_starters_main_beside_another_branch_gets_its_fresh_history(tmp_path, stub_record):
    """#430: main is the starter's main, HEAD another branch of the starter's commits: no stop."""
    root, _, values = connected(tmp_path)
    git(root, "checkout", "-q", "-b", "work")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit", "First push")) == 0, lines
    assert git(root, "rev-list", "--count", "main").strip() == "1"
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"


def test_a_resumed_run_does_not_name_the_new_root_main_over_own_commits(tmp_path, stub_record):
    """#430: a run that stopped between the new root's commit and its name (perhaps under an
    older set-up, before main was checked) must not replace a main with own commits."""
    root, _, values = connected(tmp_path)
    own = own_main_beside(root)
    git(root, "add", "-A")
    git(root, "checkout", "-q", "--orphan", fh.NEW_ROOT)
    git(root, "commit", "-q", "-m", "The new root")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First push")) == 2, lines
    assert f"Stopped: {fh.OWN_COMMITS_ON_MAIN}" in lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == own
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == fh.NEW_ROOT


def test_a_local_test_tag_on_own_main_does_not_let_a_resumed_run_rename(tmp_path, stub_record):
    """#430 review M1: in a run resumed between the new root's commit and its name, a test tag
    made here on an own main proves nothing: the starter repository does not have it there."""
    root, _, values = connected(tmp_path)
    upstream = tmp_path / "starter.git"     # the small starter's remote is the clone itself
    git(tmp_path, "clone", "-q", "--bare", str(root), str(upstream))
    git(root, "remote", "set-url", "starter", str(upstream))
    own = own_main_beside(root)
    git(root, "tag", "v9.9.9-rc1", own)
    git(root, "add", "-A")
    git(root, "checkout", "-q", "--orphan", fh.NEW_ROOT)
    git(root, "commit", "-q", "-m", "The new root")
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First push")) == 2, lines
    assert f"Stopped: {fh.OWN_COMMITS_ON_MAIN}" in lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == own
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == fh.NEW_ROOT


def test_a_resumed_run_back_on_main_still_stops_on_own_commits(tmp_path, stub_record):
    """#430: a stop before the new root's commit, with an own commit on main: back on main,
    the check reads main and stops; main is unchanged."""
    root, _, values = connected(tmp_path)
    own = own_main_beside(root)
    git(root, "add", "-A")
    git(root, "checkout", "-q", "--orphan", fh.NEW_ROOT)
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit")) == 2, lines
    assert f"Stopped: {fh.OWN_COMMITS}" in lines, lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == own


def test_no_starter_to_compare_with_stops_a_fresh_history(tmp_path, stub_record):
    """Review of #318: with no starter/main (nor origin/main) the check that main holds only
    the starter's commits cannot be made: stop, never re-root unchecked."""
    root, _, values = connected(tmp_path)
    git(root, "remote", "remove", "starter")
    before = head(root)
    run = FakeRun()
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      stages("First commit")) == 2
    assert f"Stopped: {fh.NO_STARTER}" in lines
    assert head(root) == before
    assert not any(one.startswith(("git add", "git checkout", "git commit", "git branch"))
                   for one in commands(run))


def test_the_starters_step_files_go_with_the_commit(tmp_path, stub_record):
    """Review of #318: a set-up begun before this change still has the starter's step files.
    The screen counts the commit without them (#404: no question before the commit)."""
    root, _, values = connected(tmp_path)
    starters = ["progress/steps/P3-S9.md", "progress/steps/P10-S2a.md"]
    git(root, "checkout", "-q", "HEAD", "--", *starters)
    expected = {name: data for name, data in tree_now(root).items() if name not in starters}
    expected[install_record.RECORD] = STUB_RECORD.encode()
    lines: list[str] = []
    ask = ScriptedAsk([])
    assert run_stages(context(root, ask, FakeRun(), lines, **values),
                      stages("First commit")) == 0
    ask.finished()
    screen = next(line for line in lines if line.startswith("The first commit"))
    assert f"{len(expected)} files" in screen
    # #404: "The starter stays as the remote starter" in plain words
    assert "stays as the remote" not in screen
    assert "Updates come from the starter repository (the git remote starter)." in screen
    assert tree_at(root, "HEAD") == expected


@pytest.mark.parametrize("history", ["fresh", "kept"])
def test_a_tag_clone_whose_first_commit_stops_resumes_on_the_next_run(tmp_path, stub_record,
                                                                     history):
    """#403 review I1: the README clones a release tag, so HEAD is on no branch. A hook that
    stops the first commit must leave a state the next run picks up."""
    root, origin, values = connected(tmp_path, tag=True, history=history)
    assert "main" not in git(root, "branch", "--list", "main")
    run = FakeRun({("git", "commit"): (1, "a hook stopped it\n")})
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      stages("First commit")) == 2, lines
    assert any("a hook may have stopped it" in line for line in lines)
    lines = []
    assert run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit", "First push")) == 0, lines
    assert not any(fh.OWN_COMMITS in line for line in lines)
    assert git(origin, "rev-parse", "main").strip() == git(root, "rev-parse", "main").strip()
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"
    count = git(root, "rev-list", "--count", "main").strip()
    if history == "fresh":
        assert count == "1"
    else:
        assert git(root, "rev-parse", "main^").strip() == git(root, "rev-parse", "v1.0.10").strip()


def test_a_stop_before_the_new_roots_commit_is_picked_up(tmp_path, stub_record):
    root, _, values = connected(tmp_path)
    git(root, "add", "-A")
    git(root, "checkout", "-q", "--orphan", fh.NEW_ROOT)
    ask = ScriptedAsk([])
    lines: list[str] = []
    assert run_stages(context(root, ask, FakeRun(), lines, **values),
                      stages("First commit")) == 0, lines
    assert git(root, "rev-list", "--count", "main").strip() == "1"
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"


def test_a_hook_that_stops_the_commit_leaves_main_as_it_was(tmp_path, stub_record):
    root, _, values = connected(tmp_path)
    before = head(root)
    run = FakeRun({("git", "commit"): (1, "the hook said no")})
    lines: list[str] = []
    assert run_stages(context(root, ScriptedAsk([]), run, lines, **values),
                      stages("First commit")) == 2
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"
    assert head(root) == before
    ask = ScriptedAsk([])                       # the next run makes it
    assert run_stages(context(root, ask, FakeRun(), [], **values), stages("First commit")) == 0
    assert git(root, "rev-list", "--count", "main").strip() == "1"


# --- after the first push

def pushed(tmp_path: Path) -> tuple[Path, Path, dict]:
    root, origin, values = connected(tmp_path)
    ctx = context(root, ScriptedAsk([]), FakeRun(), **values)
    assert run_stages(ctx, stages("Check the step list", "First commit", "First push")) == 0
    return root, origin, values


def test_the_push_sends_the_one_commit(tmp_path, stub_record):
    root, origin, _ = pushed(tmp_path)
    assert git(origin, "rev-list", "--count", "main").strip() == "1"
    assert git(origin, "rev-parse", "main").strip() == head(root)


def test_a_second_run_after_the_push_never_re_roots(tmp_path, stub_record):
    root, _, values = pushed(tmp_path)
    first = head(root)
    run = FakeRun({("gh", "run", "list"): (0, run_json())})
    ask = ScriptedAsk([])
    lines: list[str] = []
    assert run_stages(context(root, ask, run, lines, **values), fp.first_push_stages()) == 0, \
        lines
    assert ask.questions == []
    assert head(root) == first
    assert [line for line in lines if line.startswith("✓")][:3] == \
        ["✓ Check the step list (already done)", "✓ First commit (already done)",
         "✓ First push (already done)"]
    assert not any(one.startswith(("git add", "git checkout", "git commit", "git branch",
                                   "git push", *NEVER)) for one in commands(run))
    assert HISTORY_LINES["fresh"] in lines


def run_main(root: Path) -> tuple[int, ScriptedAsk, FakeRun, list[str]]:
    ask = ScriptedAsk([])
    run = FakeRun()
    lines: list[str] = []
    return setup_main.new_project(context(root, ask, run, lines), None), ask, run, lines


def test_the_guard_stops_a_run_after_the_first_merge(tmp_path, stub_record):
    root, origin, _ = pushed(tmp_path)
    merge_a_pull_request(root)
    before = snapshot(root)
    code, ask, run, lines = run_main(root)
    assert code == 0 and lines[0] == FINISHED and ask.questions == []
    assert snapshot(root) == before
    assert not any(one.startswith(("git add", "git checkout", "git commit", *NEVER))
                   for one in commands(run))
    mate = tmp_path / "mate"
    git(tmp_path, "clone", "-q", str(origin), str(mate))
    before = snapshot(mate)
    code, _, _, lines = run_main(mate)
    assert code == 0 and lines[0] == FINISHED and snapshot(mate) == before


def test_the_github_stage_reads_a_fresh_first_push_as_made(tmp_path, stub_record):
    from setup import github_steps as gs
    root, _, values = pushed(tmp_path)
    assert gs._first_push_made(context(root, ScriptedAsk([]), FakeRun(), **values))


def test_the_whole_path_with_a_fresh_history(tmp_path, stub_record):
    from setup import github_steps as gs

    from test_setup_github import gh_answers
    root = with_steps(tmp_path)
    origin = bare(tmp_path)
    git(root, "config", f"url.{origin}.pushInsteadOf", "https://github.com/demo-org/demo.git")
    path = npp.new_project_stages("demo") + gs.github_stages() + fp.first_push_stages()
    answers = {**gh_answers(new=True), **fake_run().answers, **ci_answers(),
               ("git", "ls-remote"): (0, "")}
    ask = ScriptedAsk([*FRESH, 1, True, "@demo-owner", True, "made"])
    lines: list[str] = []
    ctx = context(root, ask, FakeRun(answers), lines)
    assert run_stages(ctx, path) == 0, lines
    ask.finished()
    assert git(origin, "rev-list", "--count", "main").strip() == "1"
    assert git(root, "log", "-1", "--format=%B").strip().splitlines() == MESSAGE
    assert HISTORY_LINES["fresh"] in summary_lines(ctx.values)
    assert HISTORY_LINES["fresh"] in lines


# --- the flag, the summary

def test_keep_history_goes_with_new_only(capsys):
    assert setup_main.main(["--existing", "x", "--keep-history"]) == 2
    assert "--keep-history goes with --new only." in capsys.readouterr().out
    assert setup_main.parser().parse_args(["--new", "demo", "--keep-history"]).keep_history


def test_the_summary_names_the_history_and_how_to_update():
    fresh = summary_lines({"history": "fresh"})
    kept = summary_lines({"history": "kept"})
    assert any("factory/install --upgrade" in line and "docs/guides/upgrade.md" in line
               for line in fresh)
    assert any("git merge from the starter" in line for line in kept)
    assert not any("git merge" in line for line in fresh)


# --- on a copy of the real tree: the installer's record, an upgrade, the progress check

def copy_of_this_tree(target: Path) -> None:
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
                             "--exclude-standard"], capture_output=True, text=True, check=True)
    for name in sorted(set(filter(None, listed.stdout.split("\0")))):
        source = ROOT / name
        # A project made on a fresh history has its own record; the starter has none.
        if source.is_file() and not source.is_symlink() and name != install_record.RECORD:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    git(target.parent, "init", "-q", "-b", "main", str(target))
    git(target, "add", "-A")
    git(target, "commit", "-q", "-m", "The starter")


@pytest.fixture(scope="module")
def real_fresh(tmp_path_factory):
    """A clone of a copy of this starter, renamed by hand (the reset is test_fresh_project's)
    and committed by the First commit stage on a fresh history."""
    tmp = tmp_path_factory.mktemp("real")
    with pytest.MonkeyPatch.context() as patch:
        for kind in ("AUTHOR", "COMMITTER"):
            patch.setenv(f"GIT_{kind}_NAME", "Demo Owner")
            patch.setenv(f"GIT_{kind}_EMAIL", "demo@example.org")
        starter = tmp / "starter"
        copy_of_this_tree(starter)
        project = tmp / "project"
        git(tmp, "clone", "-q", str(starter), str(project))
        git(project, "remote", "rename", "origin", "starter")
        pyproject = project / "backend/pyproject.toml"
        pyproject.write_text(pyproject.read_text().replace('name = "backend"',
                                                           'name = "demo-backend"', 1))
        config = project / np.CONFIG          # as the reset leaves it (issue #333)
        config.write_text(np.project_record_settings(config.read_text()))
        lines: list[str] = []
        ctx = context(project, ScriptedAsk([]), FakeRun(), lines, name="demo",
                      issue="1", history="fresh")
        assert run_stages(ctx, stages("Check the step list", "First commit")) == 0, lines
    return starter, project


def test_the_record_is_the_installers_for_this_starter(real_fresh):
    starter, project = real_fresh
    assert git(project, "rev-list", "--count", "HEAD").strip() == "1"
    record = install_record.load(project)
    assert record is not None
    assert record.starter_commit == git(starter, "rev-parse", "HEAD").strip()
    assert record.version == (ROOT / "factory/VERSION").read_text().strip()
    assert record.tools == install_repo.BUILT and record.owner == "" and not record.new_files
    copied = {key: entry for key, entry in record.files.items() if entry.kind == "copied"}
    assert "factory/scripts/check.py" in copied and len(copied) > 50
    for key, entry in copied.items():
        assert install_record.sha256((project / key).read_bytes()) == entry.sha256, key


# The starter's own shape of these files differs from the installer's (its generated files say
# `make ai-tools`, its workflows install the browser, its shared files have no marked block):
# an upgrade leaves each as it is and puts the new version beside it as <path>.new.
OWN_SHAPE = (".claude/", ".agents/", ".codex/", ".github/workflows/",
             "factory/ai-tools/claude-code.json", "AGENTS.md", "CLAUDE.md", "Makefile",
             ".gitignore")


def test_an_upgrade_from_the_same_starter_changes_no_file_of_the_project(real_fresh):
    starter, project = real_fresh
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = install_repo.main(["--upgrade", "--dry-run", "--repo", str(project)],
                                 starter=starter)
    assert code in (0, 1), err.getvalue()
    lines = [line for line in out.getvalue().splitlines() if line.startswith("would ")]
    for line in lines:
        op, path = line.split()[1], line.split()[2].rstrip(":")
        allowed = ((op == "conflict" and path.startswith(OWN_SHAPE))
                   or line == "would seed .factory/gitleaks.toml: kept out (removed by a person)"
                   or line == f"would update {install_record.RECORD}")
        assert allowed, line
    assert not any(line.startswith("hidden ") for line in out.getvalue().splitlines())


def test_the_progress_check_is_not_run_on_the_whole_one_commit_history(real_fresh, capsys):
    _, project = real_fresh
    assert progress_check.main(["--repo", str(project), "--range", "HEAD"]) == 0
    assert "no step record on this project" in capsys.readouterr().out
    assert sorted(path.name for path in (project / "progress/steps").iterdir()) == ["README.md"]
    # The real list holds the starter's IDs and nothing else: with them gone, it goes too.
    assert not (project / "progress/step-index.txt").exists()
    assert json.loads((project / install_record.RECORD).read_text())["version"]
