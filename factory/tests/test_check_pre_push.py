"""The pre-push hook (issue #331): a push that brings no new code skips the full check, with one
line that says why. Any other push runs the full check, as before."""
import io
import subprocess
from pathlib import Path

import pytest

import check
from gate_helpers import FAIL, git, settings

ROOT = Path(__file__).resolve().parents[2]
ZERO = "0" * 40


@pytest.fixture
def clone(repo, tmp_path):
    """`repo` pushed to a bare remote, and a clone of it with `origin`."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(repo, "push", "-q", str(remote), "main")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(remote), str(work))
    git(work, "config", "user.email", "dev@example.org")
    git(work, "config", "user.name", "Dev")
    return work


def head(root, ref="HEAD"):
    return git(root, "rev-parse", ref).strip()


def empty_commit(root, message="Start #7"):
    git(root, "commit", "-q", "--allow-empty", "-m", message, "-m", "Step: P1-S1")


def change_commit(root, name="b.txt"):
    (root / name).write_text("new\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Change", "-m", "Step: P1-S1")


def push(capsys, monkeypatch, root, tmp_path, lines, url=None):
    """The hook as git calls it: the URL it pushes to as an argument, the refs on stdin.
    The lint step fails, so a full check that runs is seen as exit 2."""
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{line}\n" for line in lines)))
    config = settings(tmp_path, LINT_CMD=FAIL)
    url = str(tmp_path / "remote.git") if url is None else url
    code = check.main(["--pre-push", "--url", url, "--root", str(root)],
                      config_file=config)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def branch_line(root, branch="7-x", remote_sha=ZERO):
    return f"refs/heads/{branch} {head(root)} refs/heads/{branch} {remote_sha}"


def test_a_new_branch_with_only_the_empty_start_commit_skips_the_check(capsys, monkeypatch,
                                                                       clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    code, out, err = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 0
    lines = (out + err).strip().splitlines()
    assert len(lines) == 1
    assert "full check not run" in lines[0] and "empty" in lines[0]


def test_a_branch_with_a_changed_file_runs_the_full_check(capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    change_commit(clone)
    code, out, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2
    assert "fail     lint (" in out


def test_a_push_onto_a_branch_already_on_the_remote_counts_only_the_new_commits(
        capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    change_commit(clone)
    git(clone, "push", "-q", "--no-verify", "origin", "7-x")
    before = head(clone)
    empty_commit(clone, "nothing")
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone, remote_sha=before)])
    assert code == 0
    change_commit(clone, "c.txt")
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone, remote_sha=before)])
    assert code == 2


def test_deleting_branches_skips_the_check(capsys, monkeypatch, clone, tmp_path):
    lines = [f"(delete) {ZERO} refs/heads/old {head(clone)}",
             f"(delete) {ZERO} refs/heads/older {head(clone)}"]
    code, out, err = push(capsys, monkeypatch, clone, tmp_path, lines)
    assert code == 0
    assert "delete" in out + err


@pytest.mark.parametrize("annotated", [False, True])
def test_a_tag_of_a_commit_already_on_the_remote_skips_the_check(capsys, monkeypatch, clone,
                                                                 tmp_path, annotated):
    extra = ["-a", "-m", "Release"] if annotated else []
    git(clone, "tag", *extra, "v1.0.0")
    line = f"refs/tags/v1.0.0 {head(clone, 'v1.0.0')} refs/tags/v1.0.0 {ZERO}"
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [line])
    assert code == 0


def test_a_tag_of_a_new_commit_with_a_change_runs_the_check(capsys, monkeypatch, clone,
                                                            tmp_path):
    change_commit(clone)
    git(clone, "tag", "v1.0.1")
    line = f"refs/tags/v1.0.1 {head(clone)} refs/tags/v1.0.1 {ZERO}"
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [line])
    assert code == 2


def test_a_delete_together_with_new_code_runs_the_check(capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    change_commit(clone)
    lines = [f"(delete) {ZERO} refs/heads/old {head(clone, 'main')}", branch_line(clone)]
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, lines)
    assert code == 2


@pytest.mark.parametrize("lines", [
    [],                                              # git gave nothing: unsure
    ["not a ref line"],
    ["refs/heads/x abc refs/heads/x " + ZERO],      # not an object name
])
def test_when_the_input_is_not_clear_the_check_runs(capsys, monkeypatch, clone, tmp_path, lines):
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, lines)
    assert code == 2


def test_a_remote_commit_this_clone_does_not_have_runs_the_check(capsys, monkeypatch, clone,
                                                                 tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path,
                      [branch_line(clone, remote_sha="1" * 40)])
    assert code == 2


def test_a_merge_commit_is_never_taken_for_an_empty_one(capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "side")
    empty_commit(clone, "side")
    git(clone, "switch", "-q", "main")
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone, "mine")
    git(clone, "merge", "-q", "--no-ff", "--no-edit", "side")
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2


def test_what_is_on_the_remote_comes_from_the_remote_not_from_local_refs(capsys, monkeypatch,
                                                                          clone, tmp_path):
    # A branch pushed, then deleted on the remote: the local origin/feat is stale.
    git(clone, "switch", "-q", "-c", "feat")
    change_commit(clone, "g.txt")
    git(clone, "push", "-q", "--no-verify", "origin", "feat")
    git(tmp_path / "remote.git", "branch", "-D", "feat")
    assert head(clone, "origin/feat") == head(clone)            # still there locally
    line = f"refs/heads/feat {head(clone)} refs/heads/other {ZERO}"
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [line])
    assert code == 2


def test_a_tracking_ref_an_agent_wrote_does_not_skip_the_check(capsys, monkeypatch, clone,
                                                              tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    change_commit(clone)
    git(clone, "update-ref", "refs/remotes/origin/7-x", "HEAD")
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2


def test_a_push_url_that_is_another_repository_is_asked_itself(capsys, monkeypatch, clone,
                                                               tmp_path):
    # Fetch from origin, push to another, empty repository: nothing is there yet.
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    git(clone, "remote", "set-url", "--push", "origin", str(other))
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)], url=str(other))
    assert code == 2


def test_a_remote_that_cannot_be_asked_runs_the_check(capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    for url in ("", str(tmp_path / "missing.git")):
        code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)], url=url)
        assert code == 2


def test_a_remote_that_answers_too_slowly_runs_the_check(capsys, monkeypatch, clone, tmp_path):
    import push_check
    monkeypatch.setattr(push_check, "TIMEOUT_SECONDS", 0.001)
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2


def test_a_commit_only_under_another_kind_of_remote_ref_is_not_taken_as_checked(
        capsys, monkeypatch, clone, tmp_path):
    # refs/pull/* on GitHub holds the code of pull requests that no check has passed yet.
    git(clone, "switch", "-q", "-c", "7-x")
    change_commit(clone)
    git(clone, "push", "-q", "--no-verify", "origin", "HEAD:refs/pull/1/head")
    empty_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2


def test_a_url_that_ls_remote_would_rewrite_to_a_mirror_runs_the_check(capsys, monkeypatch,
                                                                         clone, tmp_path):
    # Fetch from a mirror B, push to A (url.B.insteadOf=A, url.A.pushInsteadOf=A). git gives
    # the hook A; `git ls-remote A` would ask B. B has the new commit, A does not.
    a_url = str(tmp_path / "remote.git")
    mirror = tmp_path / "mirror.git"
    git(tmp_path, "clone", "-q", "--bare", a_url, str(mirror))
    git(clone, "switch", "-q", "-c", "z")
    change_commit(clone, "g.txt")
    git(clone, "push", "-q", "--no-verify", str(mirror), "z")
    git(clone, "config", f"url.{mirror}.insteadOf", a_url)
    git(clone, "config", f"url.{a_url}.pushInsteadOf", a_url)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone, "z")], url=a_url)
    assert code == 2


def test_a_url_that_is_also_a_remote_name_runs_the_check(capsys, monkeypatch, clone, tmp_path):
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)], url="origin")
    assert code == 2


def test_a_push_with_new_code_by_local_knowledge_never_asks_the_remote(capsys, monkeypatch,
                                                                       clone, tmp_path):
    import push_check
    asked = []
    monkeypatch.setattr(push_check, "remote_tips",
                        lambda *args: asked.append(args) or [])
    git(clone, "switch", "-q", "-c", "7-x")
    change_commit(clone)
    code, _, _ = push(capsys, monkeypatch, clone, tmp_path, [branch_line(clone)])
    assert code == 2 and asked == []


def test_ssh_is_asked_not_to_prompt_unless_the_person_set_it(monkeypatch, clone):
    import push_check
    seen = []
    real = push_check.subprocess.run

    def spy(command, **kwargs):
        if "ls-remote" in command and "--get-url" not in command:
            seen.append(kwargs["env"].get("GIT_SSH_COMMAND"))
        return real(command, **kwargs)
    monkeypatch.setattr(push_check.subprocess, "run", spy)
    url = git(clone, "remote", "get-url", "origin").strip()
    push_check.remote_tips(clone, {"PATH": "/usr/bin:/bin"}, url)
    push_check.remote_tips(clone, {"PATH": "/usr/bin:/bin", "GIT_SSH_COMMAND": "ssh -i k"}, url)
    git(clone, "config", "core.sshCommand", "ssh -i mine")
    push_check.remote_tips(clone, {"PATH": "/usr/bin:/bin"}, url)
    assert seen == ["ssh -o BatchMode=yes", "ssh -i k", None]


def test_the_hook_hands_git_s_input_to_the_check():
    text = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    assert 'factory/scripts/check.sh --pre-push --url "$2"' in text
    assert "check.sh --full" not in text


def test_the_real_hook_skips_a_push_of_the_empty_start_commit(clone, tmp_path):
    hooks = clone / ".githooks"
    hooks.mkdir()
    (hooks / "pre-push").write_text((ROOT / ".githooks" / "pre-push").read_text())
    (hooks / "pre-push").chmod(0o755)
    scripts = clone / "factory" / "scripts"
    scripts.mkdir(parents=True)
    # A check.sh that only says what it was given: the hook's own words are under test here.
    (scripts / "check.sh").write_text('#!/bin/sh\necho "args: $*"; cat\n')
    (scripts / "check.sh").chmod(0o755)
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "tools", "-m", "Step: P1-S1")
    git(clone, "push", "-q", "--no-verify", "origin", "main")
    git(clone, "config", "core.hooksPath", ".githooks")
    git(clone, "switch", "-q", "-c", "7-x")
    empty_commit(clone)
    done = subprocess.run(["git", "-C", str(clone), "push", "origin", "7-x"],
                          capture_output=True, text=True, check=True)
    said = done.stdout + done.stderr
    assert f"args: --pre-push --url {tmp_path / 'remote.git'}" in said
    assert f"refs/heads/7-x {head(clone)} refs/heads/7-x {ZERO}" in said
