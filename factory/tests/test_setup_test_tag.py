"""#422: set-up runs from a release branch's test tag (`vx.y.z-rc1`, docs/guides/releasing.md
"2b"). The tag's commit is the starter's but not on the starter's main: a fresh history starts
from it when the starter repository has that tag on that commit. Own commits, on main or on top
of a tag, still stop the first commit."""
from pathlib import Path

import pytest
from setup import fresh_history as fh
from setup import main as setup_main
from setup import new_project_path as npp
from setup import state
from setup.stages import Context, run_stages

from setup_fakes import FakeRun, ScriptedAsk, git, write
from test_setup_first_push import bare, head, stages
from test_setup_fresh_history import FRESH, STUB_RECORD, context, tree_at, with_steps
from test_setup_new_project import fake_run

TAG = "v1.0.13-rc1"
RELEASE_STEP = "progress/steps/P9-S179.md"


@pytest.fixture(autouse=True)
def identity(monkeypatch):
    for kind in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{kind}_NAME", "Demo Owner")
        monkeypatch.setenv(f"GIT_{kind}_EMAIL", "demo@example.org")


@pytest.fixture(autouse=True)
def stub_record(monkeypatch):
    monkeypatch.setattr(fh, "record_text", lambda root: STUB_RECORD)


def release_clone(tmp_path: Path, annotated: bool = False) -> tuple[Path, Path]:
    """The starter on a repository of its own (a bare one), with a release branch one commit
    past main and its test tag; then a clone of that tag as `gh repo clone ... -- --branch
    <tag>` makes it: HEAD at the tag, no branch, `origin` the starter."""
    root = with_steps(tmp_path)
    upstream = tmp_path / "starter.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(upstream))
    git(root, "push", "-q", str(upstream), "main")
    git(root, "checkout", "-q", "-b", "release-1.0.13")
    write(root / RELEASE_STEP, "## the release's step\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Release 1.0.13", "-m", "Step: P9-S179")
    git(root, "tag", *(["-a", "-m", "test"] if annotated else []), TAG)
    git(root, "push", "-q", str(upstream), "release-1.0.13", f"refs/tags/{TAG}")
    git(root, "remote", "set-url", "origin", str(upstream))
    git(root, "fetch", "-q", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*")
    git(root, "checkout", "-q", "--detach", TAG)
    git(root, "branch", "-q", "-D", "main", "release-1.0.13")
    return root, upstream


def set_up_locally(root: Path) -> None:
    ask = ScriptedAsk(list(FRESH))
    lines: list[str] = []
    assert run_stages(context(root, ask, fake_run(), lines), npp.new_project_stages("demo")) == 0, \
        lines
    ask.finished()


def connect(root: Path, tmp_path: Path) -> dict:
    """The GitHub stage's remotes: the starter as `starter`, a new, empty `origin`."""
    git(root, "remote", "rename", "origin", "starter")
    git(root, "remote", "add", "origin", str(bare(tmp_path)))
    return {"name": "demo", "issue": "1", "repo": "demo-org/demo", "owner_type": "Organization"}


def first_commit(root: Path, values: dict) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit"))
    return code, lines


@pytest.mark.parametrize("annotated", [False, True])
def test_a_test_tag_clone_gets_its_fresh_history(tmp_path, annotated):
    root, _ = release_clone(tmp_path, annotated)
    assert state.test_tag(root) == TAG
    assert state.base_ref(root) == f"refs/tags/{TAG}"
    set_up_locally(root)
    values = connect(root, tmp_path)
    code, lines = first_commit(root, values)
    assert code == 0, lines
    assert git(root, "rev-list", "--count", "HEAD").strip() == "1"
    files = tree_at(root, "HEAD")
    # The release branch's step file is the starter's too: it leaves with the others.
    assert RELEASE_STEP not in files and "progress/steps/P3-S9.md" not in files


def test_an_own_commit_on_top_of_the_test_tag_stops(tmp_path):
    root, _ = release_clone(tmp_path)
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    assert state.test_tag(root) is None
    set_up_locally(root)
    values = connect(root, tmp_path)
    before = head(root)
    code, lines = first_commit(root, values)
    assert code == 2 and f"Stopped: {fh.OWN_COMMITS}" in lines
    assert head(root) == before


def test_a_test_tag_the_starter_does_not_have_stops(tmp_path):
    """A tag made here, on an own commit: the name alone proves nothing."""
    root, _ = release_clone(tmp_path)
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    git(root, "tag", "v1.0.13-rc2")
    set_up_locally(root)
    values = connect(root, tmp_path)
    before = head(root)
    code, lines = first_commit(root, values)
    assert code == 2, lines
    assert f"Stopped: {fh.NOT_STARTERS_TAG.format(tag='v1.0.13-rc2', remote='starter')}" in lines
    assert head(root) == before


def test_the_starters_tag_moved_elsewhere_stops(tmp_path):
    """The starter's tag names another commit than HEAD (a local tag of the same name)."""
    root, upstream = release_clone(tmp_path)
    git(root, "tag", "-d", TAG)
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    git(root, "tag", TAG)
    set_up_locally(root)
    values = connect(root, tmp_path)
    code, lines = first_commit(root, values)
    assert code == 2
    assert f"Stopped: {fh.NOT_STARTERS_TAG.format(tag=TAG, remote='starter')}" in lines
    assert git(upstream, "rev-parse", TAG).strip() != head(root)


def test_own_commits_on_main_still_stop_with_a_test_tag_about(tmp_path):
    """A test tag elsewhere does not open the door: HEAD is main with an own commit."""
    root, _ = release_clone(tmp_path)
    git(root, "checkout", "-q", "-b", "main", "origin/main")
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    set_up_locally(root)
    values = connect(root, tmp_path)
    assert state.base_ref(root) == "starter/main"
    code, lines = first_commit(root, values)
    assert code == 2 and f"Stopped: {fh.OWN_COMMITS}" in lines


@pytest.mark.parametrize("main", ["none", "tag", "starter"])
def test_a_test_tag_with_head_on_a_branch_gets_its_fresh_history(tmp_path, main):
    """#430: HEAD on a branch at the test tag; main absent, at the tag, or the starter's main."""
    root, _ = release_clone(tmp_path)
    git(root, "checkout", "-q", "-b", "work")
    if main != "none":
        git(root, "branch", "main", TAG if main == "tag" else "origin/main")
    set_up_locally(root)
    values = connect(root, tmp_path)
    assert state.base_ref(root) == f"refs/tags/{TAG}"
    lines: list[str] = []
    code = run_stages(context(root, ScriptedAsk([]), FakeRun(), lines, **values),
                      stages("First commit", "First push"))
    assert code == 0, lines
    assert git(root, "rev-list", "--count", "main").strip() == "1"


def test_own_commits_on_main_stop_a_test_tag_on_another_branch(tmp_path):
    """#430: HEAD on a branch at the starter's test tag, main with an own commit: stop."""
    root, _ = release_clone(tmp_path)
    git(root, "checkout", "-q", "-b", "main", "origin/main")
    write(root / "mine.md", "my work\n")
    git(root, "add", "mine.md")
    git(root, "commit", "-q", "-m", "My work")
    own = head(root)
    git(root, "checkout", "-q", "-b", "work", TAG)
    set_up_locally(root)
    values = connect(root, tmp_path)
    code, lines = first_commit(root, values)
    assert code == 2 and f"Stopped: {fh.OWN_COMMITS_ON_MAIN}" in lines, lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == own


def test_main_at_an_untagged_release_commit_stops_before_the_root(tmp_path):
    """#430 review S1: release commits R1 (rc1), R2 (no tag), R3 (rc2), all the starter's; main
    at R2, HEAD at rc2. On the tag path main must be in starter/main or be HEAD itself, so the
    check stops before any commit, as `name_main` would stop after it."""
    root, upstream = release_clone(tmp_path)
    git(root, "commit", "-q", "--allow-empty", "-m", "R2")
    second = head(root)
    git(root, "commit", "-q", "--allow-empty", "-m", "R3")
    git(root, "tag", "v1.0.13-rc2")
    git(root, "push", "-q", str(upstream), "HEAD:refs/heads/release-1.0.13",
        "refs/tags/v1.0.13-rc2")
    git(root, "branch", "main", second)
    git(root, "checkout", "-q", "-b", "work")
    set_up_locally(root)
    values = connect(root, tmp_path)
    before = head(root)
    code, lines = first_commit(root, values)
    assert code == 2 and f"Stopped: {fh.OWN_COMMITS_ON_MAIN}" in lines, lines
    assert git(root, "rev-parse", "refs/heads/main").strip() == second
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "work"
    assert head(root) == before


def test_a_starter_that_cannot_be_reached_stops_with_its_reason(tmp_path):
    root, upstream = release_clone(tmp_path)
    set_up_locally(root)
    values = connect(root, tmp_path)
    git(root, "remote", "set-url", "starter", str(tmp_path / "gone.git"))
    code, lines = first_commit(root, values)
    assert code == 2
    assert any("cannot be reached to check the test tag" in line for line in lines)
    assert upstream.is_dir()


def test_a_tag_on_main_reads_main_as_before(tmp_path):
    root = with_steps(tmp_path)
    git(root, "tag", "v1.0.12-rc1")
    assert state.test_tag(root) == "v1.0.12-rc1"
    assert state.base_ref(root) == "origin/main"


def test_set_up_says_it_starts_from_the_test_tag(tmp_path):
    root, _ = release_clone(tmp_path)
    lines: list[str] = []
    ctx = Context(root=root, ask=ScriptedAsk([]), run=FakeRun(), say=lines.append, values={},
                  log=tmp_path / "setup.log")
    setup_main.say_release(ctx)
    assert lines == [setup_main.FROM_TEST_TAG.format(tag=TAG)]
    assert "release" not in ctx.values


def first_commit_with(root: Path, values: dict, run: FakeRun) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = run_stages(context(root, ScriptedAsk([]), run, lines, **values), stages("First commit"))
    return code, lines


@pytest.mark.parametrize("listing", [
    # A ref whose name only ends in the tag's (ls-remote patterns match the end of the name).
    "{head}\trefs/tags/x/refs/tags/{tag}\n",
    # A warning or banner from ssh on the error output, whose first word is the commit.
    "{head} is what a banner says\n",
    "{head}\trefs/heads/{tag}\n",
])
def test_only_the_tag_itself_counts_in_the_starters_list(tmp_path, listing):
    root, _ = release_clone(tmp_path)
    set_up_locally(root)
    values = connect(root, tmp_path)
    text = listing.format(head=head(root), tag=TAG)
    code, lines = first_commit_with(root, values, FakeRun({("git", "ls-remote"): (0, text)}))
    assert code == 2
    assert f"Stopped: {fh.NOT_STARTERS_TAG.format(tag=TAG, remote='starter')}" in lines


def test_the_tag_and_its_peeled_line_count(tmp_path):
    root, _ = release_clone(tmp_path)
    set_up_locally(root)
    values = connect(root, tmp_path)
    text = f"0123abcd\trefs/tags/{TAG}\n{head(root)}\trefs/tags/{TAG}^{{}}\n"
    code, lines = first_commit_with(root, values, FakeRun({("git", "ls-remote"): (0, text)}))
    assert code == 0, lines


def test_the_starters_list_is_asked_with_a_time_limit_and_no_prompt(tmp_path):
    root, _ = release_clone(tmp_path)
    set_up_locally(root)
    values = connect(root, tmp_path)
    run = FakeRun({("git", "ls-remote"): (124, "")})
    code, lines = first_commit_with(root, values, run)
    assert code == 2
    assert any("cannot be reached to check the test tag" in line for line in lines)
    call = next(c for c in run.calls if c["command"][:2] == ["git", "ls-remote"])
    assert call["timeout"] == fh.LS_REMOTE_SECONDS and call["stdin"] == ""
    env = call["env"]
    assert isinstance(env, dict) and env["GIT_TERMINAL_PROMPT"] == "0"
