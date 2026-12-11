"""`release_push.sh <log> <mirror url>`: pushes only the checked commit as the mirror's main, and
its tag, and only from a passing log of today. The mirror is a bare repository made here."""
import datetime
import subprocess
from pathlib import Path

import pytest

from gate_helpers import git

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_push.sh"


def today():
    return datetime.datetime.now(datetime.UTC).date().isoformat()


@pytest.fixture
def work(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.test")
    git(root, "config", "user.name", "Dev")
    (root / "a.txt").write_text("a\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "First")
    git(root, "tag", "v1.0")
    return root


@pytest.fixture
def mirror(tmp_path):
    path = tmp_path / "mirror.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(path))
    return path


def head(root):
    return git(root, "rev-parse", "HEAD").strip()


def write_log(tmp_path, commit, tag="v1.0", date=None, result="pass"):
    path = tmp_path / "release-check.log"
    path.write_text(f"commit {commit}\ntag: {tag}\ndate: {date or today()}\n"
                    "step 1 tracked files: pass (0.1 s)\nresult: " + result + "\n")
    return path


def push(cwd, log, mirror):
    return subprocess.run(["sh", str(SCRIPT), str(log), str(mirror)], cwd=cwd,
                          capture_output=True, text=True, check=False)


def mirror_refs(mirror):
    return subprocess.run(["git", "-C", str(mirror), "for-each-ref",
                           "--format=%(refname) %(objectname)"],
                          capture_output=True, text=True, check=True).stdout.splitlines()


def refused(done, mirror, before=()):
    assert done.returncode == 1, done.stdout + done.stderr
    lines = (done.stdout + done.stderr).strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("release-push: refused: "), lines
    assert mirror_refs(mirror) == list(before)


def test_push_pass_log_today_tagged(work, mirror, tmp_path):
    commit = head(work)
    done = push(work, write_log(tmp_path, commit), mirror)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"pushed {commit} v1.0"
    tag = git(work, "rev-parse", "v1.0").strip()
    assert sorted(mirror_refs(mirror)) == [f"refs/heads/main {commit}", f"refs/tags/v1.0 {tag}"]


def test_refuses_failed_log(work, mirror, tmp_path):
    refused(push(work, write_log(tmp_path, head(work), result="fail"), mirror), mirror)


def test_refuses_old_log(work, mirror, tmp_path):
    old = (datetime.datetime.now(datetime.UTC).date() - datetime.timedelta(days=1)).isoformat()
    refused(push(work, write_log(tmp_path, head(work), date=old), mirror), mirror)


@pytest.mark.parametrize("tag", ["none", "ambiguous"])
def test_refuses_untagged_or_ambiguous(work, mirror, tmp_path, tag):
    refused(push(work, write_log(tmp_path, head(work), tag=tag), mirror), mirror)


def test_refuses_moved_tag(work, mirror, tmp_path):
    first = head(work)
    git(work, "commit", "-q", "--allow-empty", "-m", "Second")
    git(work, "tag", "-f", "v1.0")
    refused(push(work, write_log(tmp_path, first), mirror), mirror)


def test_refuses_missing_commit(work, mirror, tmp_path):
    refused(push(work, write_log(tmp_path, "1" * 40), mirror), mirror)


def test_refuses_non_fast_forward(work, mirror, tmp_path):
    first = head(work)
    git(work, "commit", "-q", "--allow-empty", "-m", "Only on the mirror")
    git(work, "push", "-q", str(mirror), "HEAD:refs/heads/main")
    before = mirror_refs(mirror)
    git(work, "reset", "-q", "--hard", first)
    refused(push(work, write_log(tmp_path, first), mirror), mirror, before)


def test_fast_forward_of_mirror_main(work, mirror, tmp_path):
    git(work, "push", "-q", str(mirror), "HEAD:refs/heads/main")
    git(work, "commit", "-q", "--allow-empty", "-m", "Second")
    git(work, "tag", "v1.1")
    done = push(work, write_log(tmp_path, head(work), tag="v1.1"), mirror)
    assert done.returncode == 0, done.stderr
    assert f"refs/heads/main {head(work)}" in mirror_refs(mirror)


def test_empty_mirror_allowed(work, mirror, tmp_path):
    assert mirror_refs(mirror) == []
    assert push(work, write_log(tmp_path, head(work)), mirror).returncode == 0


def test_pushes_only_main_and_that_tag(work, mirror, tmp_path, monkeypatch):
    # An annotated tag on an earlier commit, and a HOME that asks git to push such tags along.
    git(work, "tag", "-a", "old-internal", "-m", "Internal", "HEAD")
    git(work, "commit", "-q", "--allow-empty", "-m", "Second")
    commit = head(work)
    git(work, "tag", "-a", "v1.1", "-m", "Release")
    git(work, "tag", "other-tag")
    git(work, "branch", "side")
    git(work, "checkout", "-q", "-b", "later")
    git(work, "commit", "-q", "--allow-empty", "-m", "Later")
    git(work, "tag", "v2.0")
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[push]\n\tfollowTags = true\n")
    monkeypatch.setenv("HOME", str(home))
    assert push(work, write_log(tmp_path, commit, tag="v1.1"), mirror).returncode == 0
    names = sorted(line.split()[0] for line in mirror_refs(mirror))
    assert names == ["refs/heads/main", "refs/tags/v1.1"]


def test_refuses_tag_not_v(work, mirror, tmp_path):
    git(work, "tag", "release-1")
    refused(push(work, write_log(tmp_path, head(work), tag="release-1"), mirror), mirror)


def test_refuses_mirror_that_looks_like_an_option(work, tmp_path):
    done = push(work, write_log(tmp_path, head(work)), "--upload-pack=touch")
    assert done.returncode == 1
    assert done.stderr.strip().startswith("release-push: refused: ")


def test_uses_log_commit_not_local_main(work, mirror, tmp_path):
    commit = head(work)
    git(work, "commit", "-q", "--allow-empty", "-m", "Main moved")
    assert push(work, write_log(tmp_path, commit), mirror).returncode == 0
    assert f"refs/heads/main {commit}" in mirror_refs(mirror)


def test_runs_on_current_folder_repo(work, mirror, tmp_path):
    # The script lives in this repository, which does not hold the commit of `work`.
    commit = head(work)
    done = push(work, write_log(tmp_path, commit), mirror)
    assert done.returncode == 0, done.stderr
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git(elsewhere, "init", "-q", "-b", "main")
    refused(push(elsewhere, write_log(tmp_path, commit), mirror), mirror, mirror_refs(mirror))


def test_wrong_arguments(work):
    done = subprocess.run(["sh", str(SCRIPT)], cwd=work, capture_output=True, text=True,
                          check=False)
    assert done.returncode == 2
    assert "usage" in done.stderr
