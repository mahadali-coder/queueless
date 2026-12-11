"""Issue #347, task 9: make specs-init writes the first specs on a branch of its own."""
import subprocess
from pathlib import Path

import pytest

from config_file import read_config
from gate_helpers import git
from specs_init import BRANCH, run

ROOT = Path(__file__).resolve().parents[2]


def never(*_a, **_k):
    raise AssertionError("the agent must not start")


def real_run(args, **kw):
    """Real git; `make setup` is faked."""
    if args[:1] == ["make"]:
        return subprocess.CompletedProcess(args, 0)
    return subprocess.run(args, **kw)


@pytest.fixture
def tmp_repo(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    proj = tmp_path / "proj"
    subprocess.run(["git", "clone", "-q", str(origin), str(proj)], check=True)
    git(proj, "config", "user.email", "t@example.com")
    git(proj, "config", "user.name", "T")
    git(proj, "checkout", "-q", "-b", "main")
    (proj / ".factory").mkdir()
    (proj / ".factory" / "config.env").write_text("SPEC_DIR=docs/specs\n")
    git(proj, "add", ".")
    git(proj, "commit", "-q", "-m", "init")
    git(proj, "push", "-q", "origin", "main")
    return proj


def go(repo, environ=None, start_agent=never):
    return run(repo, environ or {}, start_agent, run=real_run)


def test_refused_from_an_agent(tmp_repo, capsys):
    assert go(tmp_repo, {"CLAUDECODE": "1"}) == 2
    assert "person" in capsys.readouterr().err


def test_refused_when_already_on(tmp_repo, capsys):
    cfg = tmp_repo / ".factory" / "config.env"
    cfg.write_text(cfg.read_text() + "SPEC_RULES=on\n")
    assert go(tmp_repo) == 2
    assert "already" in capsys.readouterr().err


def test_script_commits_the_switch_before_the_agent(tmp_repo):
    seen = []

    def agent(wt, prompt, **_):
        on = read_config(wt / ".factory" / "config.env")["SPEC_RULES"]
        seen.append((on, git(wt, "branch", "--show-current").strip(),
                     git(wt, "status", "--porcelain").strip()))
        return 0

    go(tmp_repo, start_agent=agent)
    assert seen == [("on", BRANCH, "")]
    # main itself stays off until the person merges the PR
    assert "SPEC_RULES" not in read_config(tmp_repo / ".factory" / "config.env")


def test_refused_when_the_branch_exists(tmp_repo, capsys):
    git(tmp_repo, "branch", BRANCH)
    assert go(tmp_repo) == 2
    assert BRANCH in capsys.readouterr().err


def test_refused_when_the_worktree_exists(tmp_repo, capsys):
    (tmp_repo.parent / f"proj-{BRANCH}").mkdir()
    assert go(tmp_repo) == 2
    assert "exists" in capsys.readouterr().err


def test_prompt_goes_to_the_agent(tmp_repo):
    got = []
    go(tmp_repo, start_agent=lambda wt, prompt, **_: got.append(prompt) or 0)
    text = got[0]
    for words in ("- [ ] <ID>: <text>", "- [ ] <ID> (manual): <text>", "spec: <ID>",
                  "docs/specs", ".factory/"):
        assert words in text, words


def spec_agent(body, test=""):
    def agent(wt, prompt, **_):
        (wt / "docs" / "specs").mkdir(parents=True)
        (wt / "docs" / "specs" / "m.md").write_text(body)
        if test:
            (wt / "tests").mkdir()
            (wt / "tests" / "test_m.py").write_text(test)
        return 0
    return agent


def test_exit_one_when_problems_remain(tmp_repo, capsys):
    body = "# M\n\n## Acceptance points\n- [ ] M-1: x\n"
    assert go(tmp_repo, start_agent=spec_agent(body)) == 1
    assert "M-1" in capsys.readouterr().out


def test_exit_zero_when_clean(tmp_repo):
    body = "# M\n\n## Acceptance points\n- [ ] M-1: x\n"
    assert go(tmp_repo, start_agent=spec_agent(body, "# spec: M-1\n")) == 0


def test_the_prompt_file_and_target_exist():
    assert (ROOT / "factory" / "next" / "specs-init-prompt.md").is_file()
    mk = (ROOT / "factory" / "factory.mk").read_text()
    assert "specs-init:" in mk and "specs_init.py" in mk


def test_the_agent_gets_the_local_models_env(tmp_repo):
    local = tmp_repo / ".factory" / "local.env"
    local.write_text("X=1\n")
    got = []
    go(tmp_repo, start_agent=lambda wt, prompt, **kw: got.append(kw["environ"]) or 0)
    assert got[0]["FACTORY_LOCAL_ENV"] == str(local)


def failing_setup(args, **kw):
    if args[:1] == ["make"]:
        return subprocess.CompletedProcess(args, 1)
    return subprocess.run(args, **kw)


def test_setup_failure_names_the_cleanup(tmp_repo, capsys):
    assert run(tmp_repo, {}, never, run=failing_setup) == 2
    err = capsys.readouterr().err
    wt = tmp_repo.parent / f"proj-{BRANCH}"
    assert f"git worktree remove {wt}" in err and f"git branch -D {BRANCH}" in err
    assert "FREE" not in err
    assert wt.exists()          # the script removes nothing itself


def test_commit_failure_names_the_cleanup(tmp_repo, capsys):
    hook = tmp_repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    assert go(tmp_repo) == 2
    err = capsys.readouterr().err
    wt = tmp_repo.parent / f"proj-{BRANCH}"
    assert f"git worktree remove {wt}" in err and f"git branch -D {BRANCH}" in err
    assert "FREE" not in err


def test_fetch_failure_leaves_nothing(tmp_repo, capsys):
    git(tmp_repo, "remote", "remove", "origin")
    assert go(tmp_repo) == 2
    assert "git worktree remove" not in capsys.readouterr().err
    assert not (tmp_repo.parent / f"proj-{BRANCH}").exists()


def test_exit_one_when_the_agent_fails(tmp_repo, capsys):
    body = "# M\n\n## Acceptance points\n- [ ] M-1: x\n"

    def agent(wt, prompt, **kw):
        spec_agent(body, "# spec: M-1\n")(wt, prompt)
        return 3
    assert go(tmp_repo, start_agent=agent) == 1
    assert "exit 3" in capsys.readouterr().out


def test_prompt_rules_for_the_gate():
    text = (ROOT / "factory" / "next" / "specs-init-prompt.md").read_text()
    for words in ("make check", "Needs a test", "(manual)"):
        assert words in text, words
    assert "nowhere" not in text
