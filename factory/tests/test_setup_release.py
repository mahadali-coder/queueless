"""#403: a new project starts from the latest release. Set-up says which release it starts
from, or, for a clone that is not at a release, one line on what that means and how to clone
the latest release. A clone of a tag has no branch: set-up still makes main."""
from pathlib import Path

from setup import main as setup_main
from setup import state
from setup.first_push import on_main
from setup.stages import Context

from setup_fakes import FakeRun, ScriptedAsk, git, make_starter

STARTER = "https://github.com/demo-org/factory-starter.git"


def clone(tmp_path: Path, tag: str | None) -> Path:
    root = make_starter(tmp_path)
    git(root, "remote", "add", "origin", STARTER)
    if tag:
        git(root, "tag", tag)
        git(root, "tag", "v0.0.1", "HEAD")       # an older tag on the same commit: the newest wins
    return root


def context(root: Path, lines: list[str]) -> Context:
    return Context(root=root, ask=ScriptedAsk([]), run=FakeRun(), say=lines.append, values={},
                   log=root.parent / "setup.log")


def test_the_release_tag_of_head(tmp_path):
    assert state.release_tag(clone(tmp_path / "a", "v1.0.10")) == "v1.0.10"
    assert state.release_tag(clone(tmp_path / "b", None)) is None


def test_set_up_says_the_release_it_starts_from(tmp_path):
    root = clone(tmp_path, "v1.0.10")
    lines: list[str] = []
    ctx = context(root, lines)
    setup_main.say_release(ctx)
    assert lines == ["Starting from the release v1.0.10."]
    assert ctx.values["release"] == "v1.0.10"


def test_a_clone_not_at_a_release_gets_one_line_with_the_way_to_the_latest(tmp_path):
    root = clone(tmp_path, None)
    lines: list[str] = []
    setup_main.say_release(context(root, lines))
    assert len(lines) == 1
    line = lines[0]
    assert "not at a release" in line and "every factory test runs on the first push" in line
    assert "gh release view -R demo-org/factory-starter --json tagName -q .tagName" in line
    assert '-- --branch "$TAG"' in line


def test_a_detached_tag_gets_main_for_the_kept_history(tmp_path):
    root = clone(tmp_path, "v1.0.10")
    git(root, "checkout", "-q", "--detach", "v1.0.10")
    git(root, "branch", "-q", "-D", "main")
    on_main(context(root, []))
    assert git(root, "symbolic-ref", "--short", "HEAD").strip() == "main"
