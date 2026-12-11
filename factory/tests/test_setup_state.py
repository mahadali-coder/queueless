"""The state readers of `factory-setup`: what a half-finished set-up has already done."""
import json
from pathlib import Path

from setup import state

from setup_fakes import FakeRun, git, make_starter, write


def test_project_name_reads_the_backend_name(tmp_path):
    root = tmp_path / "p"
    write(root / "backend/pyproject.toml", '[project]\nname = "luna-backend"\n')
    assert state.project_name(root) == "luna"


def test_project_name_is_none_for_the_starter_and_for_no_file(tmp_path):
    starter = make_starter(tmp_path)
    assert state.project_name(starter) is None
    assert state.project_name(tmp_path / "nothing") is None


def remote(root: Path, name: str, url: str) -> None:
    git(root, "remote", "add", name, url)


def test_repo_from_origin_reads_https_and_ssh(tmp_path):
    for url in ("https://github.com/acme/luna.git", "https://github.com/acme/luna",
                "git@github.com:acme/luna.git", "ssh://git@github.com/acme/luna.git"):
        root = make_starter(tmp_path / url.replace("/", "_").replace(":", "_"))
        remote(root, "starter", "https://github.com/ElevexAISystems/factory-starter.git")
        remote(root, "origin", url)
        assert state.repo_from_origin(root) == "acme/luna", url


def test_repo_from_origin_is_none_while_origin_is_the_starter(tmp_path):
    root = make_starter(tmp_path)
    remote(root, "origin", "https://github.com/ElevexAISystems/factory-starter.git")
    assert state.repo_from_origin(root) is None


def test_repo_from_origin_is_none_without_origin_or_for_another_host(tmp_path):
    root = make_starter(tmp_path)
    assert state.repo_from_origin(root) is None
    remote(root, "starter", "https://github.com/ElevexAISystems/factory-starter.git")
    remote(root, "origin", "https://example.com/acme/luna.git")
    assert state.repo_from_origin(root) is None


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def with_base(tmp_path: Path, name: str) -> Path:
    """A starter clone with steps/P1-S1.md in the base ref `name` (e.g. starter/main)."""
    root = make_starter(tmp_path)
    write(root / "progress/steps/P1-S1.md", "old\n")
    write(root / "progress/steps/README.md", "about\n")
    commit(root, "Add a step")
    git(root, "update-ref", f"refs/remotes/{name}", "HEAD")
    return root


def test_new_step_finds_the_one_new_step_file(tmp_path):
    root = with_base(tmp_path, "starter/main")
    write(root / "progress/steps/P9-S5.md", "new\n")
    assert state.new_step(root) == "P9-S5"


def test_new_step_uses_origin_main_before_the_rename(tmp_path):
    root = with_base(tmp_path, "origin/main")
    write(root / "progress/steps/P9-S5.md", "new\n")
    commit(root, "Work\n\nStep: P9-S5")
    assert state.new_step(root) == "P9-S5"


def test_new_step_falls_back_to_the_step_line_of_head(tmp_path):
    root = with_base(tmp_path, "starter/main")
    write(root / "other.txt", "x\n")
    commit(root, "Start the work\n\nStep: P9-S7")
    assert state.new_step(root) == "P9-S7"


def test_new_step_is_none_when_nothing_is_new(tmp_path):
    root = with_base(tmp_path, "starter/main")
    assert state.new_step(root) is None


def test_new_step_is_none_without_a_base_ref(tmp_path):
    assert state.new_step(make_starter(tmp_path)) is None


def issues(*items: tuple[int, str]) -> FakeRun:
    body = json.dumps([{"number": n, "title": t} for n, t in items])
    return FakeRun({("gh", "issue", "list"): (0, body)})


def test_setup_issue_matches_the_exact_title(tmp_path):
    run = issues((3, "Set up the project now"), (4, "set up the project"),
                 (7, "Set up the project"))
    assert state.setup_issue(run, tmp_path, "acme/luna") == 7
    assert run.calls[0]["command"] == ["gh", "issue", "list", "--repo", "acme/luna", "--state",
                                       "all", "--json", "number,title", "--limit", "200"]


def test_setup_issue_is_none_without_a_match_or_when_gh_fails(tmp_path):
    assert state.setup_issue(issues((3, "Set up the project now")), tmp_path, "a/b") is None
    failing = FakeRun({("gh",): (1, "no")})
    assert state.setup_issue(failing, tmp_path, "a/b") is None
    assert state.setup_issue(FakeRun({("gh",): (0, "not json")}), tmp_path, "a/b") is None



def test_after_the_rename_and_before_origin_is_added(tmp_path):
    root = with_base(tmp_path, "starter/main")
    remote(root, "starter", "https://github.com/ElevexAISystems/factory-starter.git")
    write(root / "progress/steps/P9-S5.md", "new\n")
    assert state.repo_from_origin(root) is None
    assert state.new_step(root) == "P9-S5"
